"""五期 A54 待确认卡进质量门禁（docs/交付链人机分工与页面.md）：
“影响正文”的卡（事实、发现、定制项、方案取舍、与确认单矛盾等，card_model.gate_of）未处理，提交签署与签署都拦；
“提示”类卡只提醒不拦；选“不采纳”须写理由；带推荐的卡可一键全部按推荐处理（记“按默认写法”，签署时显示处数）；
D1 改为顾问手动提交。虚拟客户，模型打桩。"""
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import Confirmation, Project
from app.project import autoflow, card_model

from .test_a26_deliv import _draft, _review, _url, model, team  # noqa: F401  model、team 是 fixture

OPTS = [{"key": "A", "text": "按方案一写"}, {"key": "B", "text": "按方案二写"}]


def _card(code: str, kind: str, dcode: str = "D4", recommendation: str = "", options=None, section=None) -> int:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        c = Confirmation(project_id=p.id, kind=kind, title=f"{kind}测试卡", agent="方案设计 Agent",
                         deliverable_code=dcode, options=options or OPTS, recommendation=recommendation,
                         section_seq=section, status="open")
        db.add(c)
        db.commit()
        return c.id


def test_gate_kinds_split():
    assert card_model.gate_of("方案取舍") and card_model.gate_of("发现表确认") and card_model.gate_of("定制项确认")
    assert not card_model.gate_of("补资料") and not card_model.gate_of("范围确认")


def test_open_body_card_blocks_submit_and_sign(team, model):  # noqa: F811
    code, _, member, mgr, _ = team
    _draft(member, code)
    _review(member, code)
    cid = _card(code, "方案取舍")
    state = member.get(_url(code, "D4", "signoff")).json()
    assert state["gate"] is False and any("影响正文" in x for x in state["reasons"])
    r = member.post(_url(code, "D4", "signoff/submit"), json={})
    assert r.status_code == 409 and any("影响正文" in x for x in r.json()["detail"]["reasons"])

    assert member.post(f"/api/confirmations/{cid}/resolve", json={"choice": "A"}).status_code == 200
    assert member.post(_url(code, "D4", "signoff/submit"), json={}).status_code == 200
    _card(code, "发现表确认")                          # 提交后又冒出一张影响正文的卡：签署也拦
    r = mgr.post(_url(code, "D4", "signoff/sign"), json={})
    assert r.status_code == 409 and any("影响正文" in x for x in r.json()["detail"]["reasons"])


def test_hint_card_only_reminds(team, model):  # noqa: F811
    code, _, member, mgr, _ = team
    _draft(member, code)
    _review(member, code)
    _card(code, "补资料")
    state = member.get(_url(code, "D4", "signoff")).json()
    assert not any("影响正文" in x for x in state["reasons"])
    assert any("提示" in x for x in state["notes"])
    assert member.post(_url(code, "D4", "signoff/submit"), json={}).status_code == 200
    assert mgr.post(_url(code, "D4", "signoff/sign"), json={}).status_code == 200


def test_not_adopt_needs_reason_then_passes(team, model):  # noqa: F811
    code, _, member, _, _ = team
    _draft(member, code)
    _review(member, code)
    cid = _card(code, "客户意见", options=[{"key": "A", "text": "采纳，进入修订稿"}, {"key": "B", "text": "不采纳，保留原文"}])
    r = member.post(f"/api/confirmations/{cid}/resolve", json={"choice": "B"})
    assert r.status_code == 422 and "理由" in r.json()["detail"]
    assert member.post(f"/api/confirmations/{cid}/resolve",
                       json={"choice": "B", "resolution": "与正文口径一致，保留"}).status_code == 200
    assert member.post(_url(code, "D4", "signoff/submit"), json={}).status_code == 200


def test_accept_all_recommended_marks_default(team, model):  # noqa: F811
    code, _, member, mgr, _ = team
    _draft(member, code)
    _review(member, code)
    a = _card(code, "方案取舍", recommendation="A", section=1)
    b = _card(code, "方案取舍", recommendation="", options=OPTS)     # 没有推荐：留给顾问
    r = member.post(_url(code, "D4", "cards/accept-recommended"), json={})
    assert r.status_code == 200 and r.json()["resolved"] == 1 and r.json()["skipped"] == 1
    with SessionLocal() as db:
        ca, cb = db.get(Confirmation, a), db.get(Confirmation, b)
        assert ca.status == "resolved" and ca.choice == "A" and card_model.DEFAULT_MARK in ca.resolution
        assert cb.status == "open"
    assert member.post(f"/api/confirmations/{b}/resolve", json={"choice": "B"}).status_code == 200
    assert member.post(_url(code, "D4", "signoff/submit"), json={}).status_code == 200
    state = mgr.get(_url(code, "D4", "signoff")).json()
    assert state["defaulted"] == 1 and state["defaulted_sections"] == [1]


def test_d1_not_auto_submitted_by_default():
    assert get_settings().auto_submit_deliverables == "D2,D6,D8"
    assert "D1" not in autoflow.auto_submit_codes()
