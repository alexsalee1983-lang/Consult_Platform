"""五期 A66 冻结点与影响卡（docs/交付链人机分工与页面.md 第七节 4）：
下游可先起草，签署前须上游客户意见已处理（D4→D5，D5→D6、D7）；上游签署时如在下游起草之后改过，
给下游发一张影响卡（哪几章受影响，刷新或保持），不只标“需更新”。虚拟客户，模型打桩。"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Confirmation, Project
from app.project import card_model, freeze

from .test_a26_deliv import _draft, _review, _url, model, team  # noqa: F401  model、team 是 fixture


def _impact_cards(code: str) -> list[Confirmation]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return list(db.scalars(select(Confirmation).where(Confirmation.project_id == p.id,
                                                          Confirmation.kind == freeze.IMPACT)))


def _sign(member, mgr, code: str, dcode: str):
    _review(member, code, dcode)
    r = member.post(_url(code, dcode, "signoff/submit"), json={})
    if r.status_code != 200:
        return r
    return mgr.post(_url(code, dcode, "signoff/sign"), json={})


def test_freeze_map_and_impact_card_is_gate_kind():
    assert {k: freeze.UPSTREAM[k] for k in ("D5", "D6", "D7")} == {"D5": ("D4",), "D6": ("D5",), "D7": ("D5",)}
    assert freeze.downstream_of("D5") == ["D6", "D7", "D8"]   # A81 补 D5→D8
    assert card_model.gate_of(freeze.IMPACT)


def test_downstream_signoff_waits_for_upstream_client_feedback(team, model):  # noqa: F811
    code, _, member, mgr, _ = team
    _draft(member, code, "D4")
    assert _sign(member, mgr, code, "D4").status_code == 200
    r = member.post(_url(code, "D4", "client-feedback"), json={"items": [{"section": 1, "text": "BANK-A 希望补人数口径"}]})
    cid = r.json()["confirmations"][0]

    _draft(member, code, "D5")                         # 下游可先起草
    r = _sign(member, mgr, code, "D5")
    assert r.status_code == 409
    assert any("D4" in x and "客户意见" in x for x in r.json()["detail"]["reasons"])
    assert member.get(_url(code, "D5", "signoff")).json()["gate"] is False

    assert member.post(f"/api/confirmations/{cid}/resolve",
                       json={"choice": "B", "resolution": "口径与正文一致，不改"}).status_code == 200
    reasons = member.get(_url(code, "D5", "signoff")).json()["reasons"]
    assert not any("客户意见" in x for x in reasons)     # 冻结点放行（D5 自身的平台规则另算）


def test_upstream_change_after_downstream_draft_sends_impact_card(team, model):  # noqa: F811
    code, _, member, mgr, _ = team
    _draft(member, code, "D5")                         # 下游先起草
    _draft(member, code, "D4")                         # 上游之后才写
    assert _sign(member, mgr, code, "D4").status_code == 200

    cards = _impact_cards(code)
    assert len(cards) == 1
    c = cards[0]
    assert (c.deliverable_code, c.subject, c.status, c.recommendation, c.agent_code) == ("D5", "D4>D5", "open", "A", "")
    assert "第 1、2 章" in c.title and "D4" in c.title
    assert "BANK" not in c.title + c.reason + c.impact       # 不带正文
    # 影响卡未处理，下游不能提交签署
    r = _sign(member, mgr, code, "D5")
    assert r.status_code == 409 and any("影响卡" in x for x in r.json()["detail"]["reasons"])
    # 统一卡片：卡门禁、卡在顾问
    items = member.get(f"/api/projects/{code}/cards").json()
    card = next(x for x in items if x["id"] == c.id)
    assert card["gate"] is True and card["owner"] == "consultant"

    # 选“刷新”：受影响章标“需更新”
    assert member.post(f"/api/confirmations/{c.id}/resolve", json={"choice": "A"}).status_code == 200
    secs = member.get(f"/api/projects/{code}/deliverables/D5").json()["sections"]
    assert all(s["stale"] for s in secs)


def test_keep_needs_reason_and_no_card_when_upstream_unchanged(team, model, monkeypatch):  # noqa: F811
    from app.services import storage

    from .test_client_ack import _ack                   # 延迟导入：test_client_ack 引用本文件的 _sign
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, content_type="": None)
    code, _, member, mgr, _ = team
    _draft(member, code, "D5")
    _draft(member, code, "D4")
    assert _sign(member, mgr, code, "D4").status_code == 200
    c = _impact_cards(code)[0]
    assert member.post(f"/api/confirmations/{c.id}/resolve", json={"choice": "B"}).status_code == 422
    assert member.post(f"/api/confirmations/{c.id}/resolve",
                       json={"choice": "B", "resolution": "改动只涉及措辞，D5 不受影响"}).status_code == 200
    secs = member.get(f"/api/projects/{code}/deliverables/D5").json()["sections"]
    assert not any(s["stale"] for s in secs)            # 保持：不标需更新
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d4 = next(d for d in p.deliverables if d.code == "D4")
        assert freeze.on_signed(db, p, d4) == 0         # 保持之后上游没再改：不重发
        assert any("客户确认记录" in r for r in freeze.reasons(db, next(d for d in p.deliverables if d.code == "D5")))
    assert _ack(member, code).status_code == 201        # A69：D4 签署后登记客户确认，冻结点才放行
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert freeze.reasons(db, next(d for d in p.deliverables if d.code == "D5")) == []


def test_no_impact_card_when_downstream_drafted_after_upstream(team, model):  # noqa: F811
    code, _, member, mgr, _ = team
    _draft(member, code, "D4")
    _draft(member, code, "D5")                         # 下游晚于上游写：不受影响
    assert _sign(member, mgr, code, "D4").status_code == 200
    assert _impact_cards(code) == []
