"""五期 A67 卡片上限与抽检（docs/交付链人机分工与页面.md 第七节 5）：每份交付件只出影响最大的若干张卡，
其余按推荐自动处理并进抽检；某类卡抽检推翻率高，自动恢复为每次都出（app/project/card_cap.py）。"""
import secrets

import pytest
from sqlalchemy import select

from app.agents import tools
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Confirmation, Deliverable, Project, User
from app.project import card_cap, card_model, runs
from app.seed import DELIVERABLES
from app.services import automation_ledger

from .conftest import create_user, logged_in_client


def _args(kind: str, title: str, deliverable: str = "D5", rec: str = "A") -> dict:
    return {"kind": kind, "title": title, "options": ["A 按托管夜间初筛", "B 扩编到 10 人"], "recommendation": rec,
            "reason": "前提 1 本期不扩编", "impact": "选 B 需重做人力测算", "deliverable": deliverable}


@pytest.fixture()
def proj(monkeypatch):
    monkeypatch.setattr(get_settings(), "card_cap", 2)
    monkeypatch.setattr(get_settings(), "card_spot_rate", 1.0)
    code = f"CAP-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行")
        p.deliverables = [Deliverable(code=f"D{i + 1}", title=t) for i, t in enumerate(DELIVERABLES)]
        db.add(p)
        db.commit()
    name = create_user(("consultant",), {code: "member"})
    yield code, name


def _send(name, code: str, args: dict) -> dict:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == name[0]))
        return tools.invoke(db, user, "solution-designer", "confirm.create", args, code)


def _fresh_kind(monkeypatch) -> str:
    """每个用例用一个新类型，免得共享库里别的用例的抽检结论影响这一类的状态。"""
    kind = f"测试类{secrets.token_hex(2)}"
    monkeypatch.setattr(card_cap, "CAPPABLE", frozenset({*card_cap.CAPPABLE, kind}))
    from app.project import confirmations
    monkeypatch.setattr(confirmations, "KINDS", (*confirmations.KINDS, kind))
    return kind


def test_over_cap_auto_resolved_by_recommendation_and_sampled(proj, monkeypatch):
    code, name = proj
    kind = _fresh_kind(monkeypatch)
    a = _send(name, code, _args(kind, "卡一"))
    b = _send(name, code, _args(kind, "卡二"))
    c = _send(name, code, _args(kind, "卡三"))
    assert a["status"] == b["status"] == "open"
    assert c["status"] == "resolved" and c["choice"] == "A" and "自动处理" in c["resolution"]   # Agent 照推荐继续
    other = _send(name, code, _args(kind, "别的交付件", deliverable="D6"))                        # 上限按交付件算
    assert other["status"] == "open"
    with SessionLocal() as db:
        card = db.get(Confirmation, c["id"])
        assert card.resolved_by == card_cap.AUTO_BY and card.spot_check == "pending"
        a_log = db.scalars(select(AuditLog).where(AuditLog.action == "confirmation.auto_resolve")
                           .order_by(AuditLog.id.desc())).first()
    assert "卡三" not in a_log.detail and '"sampled": true' in a_log.detail
    with logged_in_client(app, name) as cl:
        listed = cl.get(f"/api/projects/{code}/cards", params={"status": "resolved"}).json()
        item = next(x for x in listed if x["id"] == c["id"])
        assert item["auto"] and item["spot_check"] == "pending"
        queue = cl.get(f"/api/projects/{code}/cards/spot-checks").json()
        assert [x["id"] for x in queue] == [c["id"]]


def test_mandatory_and_unrecommended_cards_always_shown(proj, monkeypatch):
    code, name = proj
    kind = _fresh_kind(monkeypatch)
    _send(name, code, _args(kind, "卡一"))
    _send(name, code, _args(kind, "卡二"))
    no_rec = _send(name, code, {**_args(kind, "没有推荐"), "recommendation": ""})
    knowledge = _send(name, code, _args("入库确认", "这条做法要不要入库"))       # 公司经验认可只能人来
    assert no_rec["status"] == "open" and knowledge["status"] == "open"
    assert not card_cap.cappable("客户意见") and not card_cap.cappable("发现表确认") and card_cap.cappable("方案取舍")


def test_unsampled_auto_card_not_in_queue(proj, monkeypatch):
    code, name = proj
    monkeypatch.setattr(get_settings(), "card_spot_rate", 0.0)
    kind = _fresh_kind(monkeypatch)
    for t in ("卡一", "卡二"):
        _send(name, code, _args(kind, t))
    c = _send(name, code, _args(kind, "卡三"))
    with SessionLocal() as db:
        assert db.get(Confirmation, c["id"]).spot_check == ""
    with logged_in_client(app, name) as cl:
        assert cl.get(f"/api/projects/{code}/cards/spot-checks").json() == []


def test_spot_pass_keeps_and_fail_reopens_then_kind_always_shown(proj, monkeypatch):
    code, name = proj
    kind = _fresh_kind(monkeypatch)
    for t in ("卡一", "卡二"):
        _send(name, code, _args(kind, t))
    ok = _send(name, code, _args(kind, "卡三"))
    bad = _send(name, code, _args(kind, "卡四"))
    with logged_in_client(app, name) as cl:
        r = cl.post(f"/api/projects/{code}/cards/{ok['id']}/spot-check", json={"passed": True})
        assert r.status_code == 200 and r.json()["spot_check"] == "passed" and r.json()["status"] == "resolved"
        assert cl.post(f"/api/projects/{code}/cards/{ok['id']}/spot-check", json={"passed": True}).status_code == 422
        r = cl.post(f"/api/projects/{code}/cards/{bad['id']}/spot-check", json={"passed": False})
        assert r.status_code == 200 and r.json()["status"] == "open" and r.json()["spot_check"] == "failed"
        assert r.json()["choice"] == "" and not r.json()["auto"]            # 退回人工重新处理
        assert cl.get(f"/api/projects/{code}/cards/spot-checks").json() == []
    with SessionLocal() as db:
        assert card_cap.state(db, kind)["state"] == "tight"
    # 推翻率高：这一类之后每张都出（即使超上限），出的卡人处理后的结论继续算样本
    shown = _send(name, code, _args(kind, "卡五"))
    assert shown["status"] == "open"
    with SessionLocal() as db:
        assert db.get(Confirmation, shown["id"]).spot_check == "pending"
    with logged_in_client(app, name) as cl:
        assert cl.post(f"/api/confirmations/{shown['id']}/resolve", json={"choice": "A"}).status_code == 200
        assert cl.get(f"/api/projects/{code}/cards/spot-checks").json() == []   # 人已处理过，不进抽检队列
    with SessionLocal() as db:
        assert db.get(Confirmation, shown["id"]).spot_check == "passed"
        assert card_cap.state(db, kind)["state"] == "tight"           # 连续通过不够，仍每张都出
        monkeypatch.setattr(automation_ledger, "RECOVER", 1)           # 攒够连续通过：自动恢复
        assert card_cap.state(db, kind)["state"] != "tight"


def test_stats_count_auto_and_spot_for_confirmations(proj, monkeypatch):
    code, name = proj
    kind = _fresh_kind(monkeypatch)
    for t in ("卡一", "卡二"):
        _send(name, code, _args(kind, t))
    c = _send(name, code, _args(kind, "卡三"))
    with logged_in_client(app, name) as cl:
        cl.post(f"/api/projects/{code}/cards/{c['id']}/spot-check", json={"passed": False})
    _send(name, code, _args(kind, "卡四"))                   # 推翻后每次都出：卡四照常出
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        row = next(r for r in card_model.stats(db, [pid]) if r["type"] == card_model.CARD)
    assert row["spot_checked"] == 1 and row["spot_failed"] == 1 and row["auto"] == 0   # 退回人工后不再算自动
    assert row["open"] == 4


def test_run_sends_gate_cards_first():
    cards = [{"kind": "证据不足", "title": "x"}, {"kind": "方案取舍", "title": "y"}]
    assert [c["title"] for c in runs.by_impact(cards)] == ["y", "x"]


def test_non_member_404(proj):
    code, _ = proj
    other = create_user(("consultant",), {"MFG-C": "member"})
    with logged_in_client(app, other) as cl:
        assert cl.get(f"/api/projects/{code}/cards/spot-checks").status_code == 404
        assert cl.post(f"/api/projects/{code}/cards/1/spot-check", json={"passed": True}).status_code == 404
