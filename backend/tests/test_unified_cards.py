"""五期 A65 统一卡片模型（docs/交付链人机分工与页面.md 第七节 3）：事实确认、确认卡、方案取舍卡、定制项确认、
客户批注卡并成一种卡片（类型、影响、选项、推荐、推翻须写理由、是否卡门禁、卡在谁）；
全景“卡在谁”与健康看板的卡片统计用同一口径（app/project/card_model.py）。"""
import secrets

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import Confirmation, Deliverable, Project
from app.models.survey import SurveyAnswer, SurveyPack, SurveyQuestion
from app.project import card_model
from app.seed import DELIVERABLES

from .conftest import create_user, logged_in_client

TRADE = {"kind": "方案取舍", "title": "一期人力模型选哪一种？", "agent": "方案设计 Agent", "deliverable_code": "D5",
         "options": [{"key": "A", "text": "6 人白班"}, {"key": "B", "text": "扩编到 10 人"}],
         "recommendation": "A", "impact": "选 B 需重做人力测算"}


@pytest.fixture()
def proj():
    code = f"UCD-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行")
        p.deliverables = [Deliverable(code=f"D{i + 1}", title=t) for i, t in enumerate(DELIVERABLES)]
        db.add(p)
        db.commit()
    name = create_user(("consultant",), {code: "member"})
    yield code, name


def _pid(code: str) -> int:
    with SessionLocal() as db:
        return db.scalar(select(Project.id).where(Project.code == code))


def _card(code: str, **kw) -> int:
    with SessionLocal() as db:
        c = Confirmation(project_id=_pid(code), **{**TRADE, **kw})
        db.add(c)
        db.commit()
        return c.id


def _answer(code: str, qid: str, status: str, spot: str = "") -> None:
    with SessionLocal() as db:
        if db.scalar(select(SurveyQuestion.id).where(SurveyQuestion.qid == qid)) is None:
            db.add(SurveyQuestion(qid=qid, control="SOC-ORG", kind="closed", text="夜间值守现状",
                                  options=[{"key": "A", "label": "有专人值守"}, {"key": "B", "label": "无人值守"}]))
        p = SurveyPack(project_id=_pid(code), code=f"P-{secrets.token_hex(3)}", pack_hash="0" * 64, tier="standard", qids=[qid],
                       created_by="t")
        db.add(p)
        db.flush()
        db.add(SurveyAnswer(project_id=p.project_id, pack_id=p.id, qid=qid, control="SOC-ORG",
                            respondent_role="安全运营负责人", kind="closed", value="A", fact_status=status,
                            spot_check=spot))
        db.commit()


def test_kind_maps_to_five_types_with_gate_and_owner():
    t = card_model.type_of
    assert t("方案取舍") == "方案取舍"
    assert t("定制项确认") == t("定制项审批") == "定制项确认"
    assert t("客户意见") == t("意见处理") == "客户批注"
    assert t("证据不足") == t("发现表确认") == t("系统卡住") == "确认卡"
    assert card_model.gate_of("方案取舍") and card_model.gate_of("发现表确认") and card_model.gate_of("客户意见")
    assert not card_model.gate_of("证据不足") and not card_model.gate_of("系统卡住")
    assert card_model.owner_of("定制项审批") == "manager" and card_model.owner_of("方案取舍") == "consultant"


def test_unified_list_covers_confirmations_and_facts(proj):
    code, name = proj
    cid = _card(code)
    _card(code, kind="定制项审批", title="定制项审批 · D5 · 增删章节", deliverable_code="D5")
    _card(code, kind="证据不足", title="缺少值班记录", recommendation="", options=[])
    qid = f"UQ-{secrets.token_hex(2)}"
    _answer(code, qid, "pending")
    _answer(code, qid, "pending")                                   # 同一题两条待确认：合成一张卡
    _answer(code, f"UQ-{secrets.token_hex(2)}", "auto", spot="pending")   # 自动确认：不进待确认，进统计
    with logged_in_client(app, name) as c:
        rows = c.get(f"/api/projects/{code}/cards").json()
        assert c.get(f"/api/projects/{code}/cards?status=bad").status_code == 422
    by_type = {}
    for r in rows:
        by_type.setdefault(r["type"], []).append(r)
        assert {"key", "source", "type", "kind", "title", "impact", "options", "recommendation", "override_reason",
                "gate", "owner", "status", "deliverable"} <= set(r)
    trade = next(r for r in rows if r["source"] == "confirmation" and r["id"] == cid)
    assert trade["key"] == f"c:{cid}" and trade["gate"] and trade["override_reason"] and trade["owner"] == "consultant"
    assert by_type["定制项确认"][0]["owner"] == "manager"
    hint = by_type["确认卡"][0]
    assert not hint["gate"] and not hint["override_reason"]          # 没有推荐：无从推翻
    facts = by_type["事实确认"]
    assert len(facts) == 1 and facts[0]["source"] == "fact" and facts[0]["deliverable"] == "D3"
    assert facts[0]["gate"] and facts[0]["owner"] == "consultant" and qid in facts[0]["title"]


def test_override_needs_reason(proj):
    code, name = proj
    cid = _card(code)
    with logged_in_client(app, name) as c:
        r = c.post(f"/api/confirmations/{cid}/resolve", json={"choice": "B"})
        assert r.status_code == 422 and "理由" in r.json()["detail"]
        r = c.post(f"/api/confirmations/{cid}/resolve", json={"choice": "B", "resolution": "客户已批扩编预算"})
        assert r.status_code == 200
    cid2 = _card(code, title="另一张")
    with logged_in_client(app, name) as c:
        assert c.post(f"/api/confirmations/{cid2}/resolve", json={"choice": "A"}).status_code == 200


def test_owner_and_stats_share_one_rule(proj):
    code, name = proj
    _card(code, kind="定制项审批", title="定制项审批 · D5 · 增删章节")
    _card(code)
    done = _card(code, title="已推翻")
    with SessionLocal() as db:
        c = db.get(Confirmation, done)
        c.status, c.choice, c.resolution = "resolved", "B", "客户已批"
        db.commit()
    qid = f"UQ-{secrets.token_hex(2)}"
    _answer(code, qid, "pending")
    _answer(code, f"UQ-{secrets.token_hex(2)}", "auto", spot="failed")
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        rows = card_model.list_cards(db, p, "open")
        s = {x["type"]: x for x in card_model.stats(db, [p.id])}
    lanes = {r["key"]: r["owner"] for r in rows}
    assert sorted(lanes.values()) == ["consultant", "consultant", "manager"]
    assert s["方案取舍"]["open"] == 1 and s["方案取舍"]["resolved"] == 1 and s["方案取舍"]["overridden"] == 1
    assert s["定制项确认"]["open"] == 1 and s["定制项确认"]["gate_open"] == 1
    assert s["事实确认"]["open"] == 1 and s["事实确认"]["auto"] == 1 and s["事实确认"]["spot_failed"] == 1
    with logged_in_client(app, name) as c:                       # 项目健康（自动化账本）带同一份统计
        api = {x["type"]: x for x in c.get(f"/api/projects/{code}/automation").json()["cards"]}
    assert api == s


def test_panorama_lanes_use_card_owner():
    from app.core.permissions import CONSULTANT
    from app.models import User
    from app.project import configs
    pm = create_user(roles=(CONSULTANT,))
    code = f"BANK-U{secrets.token_hex(2).upper()}"
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == pm[0]))
        configs.create(db, actor=pm[0], code=code, tier="standard", manager=user, product="SOC")
    _card(code, kind="定制项审批", title="定制项审批 · D5 · 增删章节")
    _card(code)
    _answer(code, f"UQ-{secrets.token_hex(2)}", "pending")
    with logged_in_client(app, pm) as c:
        pano = c.get(f"/api/projects/{code}/panorama").json()
    cards = [n for n in pano["nodes"] if n["type"] == "card"]
    assert sorted(n["lane"] for n in cards) == ["consultant", "consultant", "manager"]
    fact = next(n for n in cards if n["id"].startswith("facts:"))
    assert fact["card_type"] == "事实确认" and fact["target"].endswith("/deliverables/D3")
    assert next(n for n in pano["nodes"] if n["id"] == "deliv:D3")["status"] == "blk"


def test_cards_member_only(proj):
    code, _ = proj
    outsider = create_user(("consultant",), {})
    with logged_in_client(app, outsider) as c:
        assert c.get(f"/api/projects/{code}/cards").status_code == 404
