"""六期 #1658：平台接入调研访谈 Agent 实时挂点（notes.anchor，research-interview 模式 G）。

速记存下后走 jobs.enqueue() 经 agents/call.py 调 Agent；把握度 ≥0.6 挂 Agent 给的检查点（记 agent），
低于 0.6 显示“未挂点”；顾问指定或改过的不覆盖；严格保护、网关不可用时不调用，保留默认挂点。虚拟客户数据。
"""
from sqlalchemy import select

from app.agents import call
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, MeetingItem
from app.project import research
from app.services import gateway, jobs

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_onsite_research_1585 import _base, _mark, _note, _session, proj  # noqa: F401


def _fake(monkeypatch, data=None, exc: Exception | None = None) -> list[dict]:
    seen: list[dict] = []

    def fake(db, code, message, **kw):
        seen.append({"code": code, "message": message, **kw})
        if exc is not None:
            raise exc
        return call.Result(completion=type("C", (), {"demo": False})(), data=data, version="v", level="standard")

    monkeypatch.setattr(call, "call", fake)
    return seen


def _run() -> None:
    with SessionLocal() as db:
        while jobs.run_once(db, "test-worker", kinds=[research.ANCHOR_JOB]):
            pass


def _item(iid: int) -> MeetingItem:
    with SessionLocal() as db:
        return db.get(MeetingItem, iid)


def test_agent_anchor_high_confidence(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    seen = _fake(monkeypatch, {"checkpoint": "CP-OPS-02", "confidence": 0.82})
    s = _session(lead, code)
    card = _mark(lead, code, s["id"], "card", "CP-ORG-01")
    _mark(lead, code, s["id"], "card", "CP-OPS-02")
    n = _note(lead, code, s["id"], "fact", text="夜班有值班表", card_id=card["id"])
    assert n["checkpoint_by"] == "default"
    _run()
    i = _item(n["id"])
    assert (i.checkpoint, i.checkpoint_by, i.rev) == ("CP-OPS-02", "agent", 1)
    assert seen[0]["code"] == "research-interview" and "模式 G" in seen[0]["extra"]
    assert "CP-OPS-02" in seen[0]["message"] and "夜班有值班表" in seen[0]["message"]
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == research.ANCHOR_ACTION)
                       .order_by(AuditLog.id.desc())).first()
        assert a is not None and "夜班" not in (a.detail or "")      # 红线 4：不记速记原文


def test_agent_low_confidence_unanchored(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    _fake(monkeypatch, {"checkpoint": "CP-OPS-02", "confidence": 0.4})
    s = _session(lead, code)
    card = _mark(lead, code, s["id"], "card", "CP-ORG-01")
    n = _note(lead, code, s["id"], "fact", text="说不清", card_id=card["id"])
    _run()
    i = _item(n["id"])
    assert (i.checkpoint, i.checkpoint_by) == ("", "agent")                 # 界面显示“未挂点”


def test_agent_unknown_checkpoint_ignored(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    _fake(monkeypatch, {"checkpoint": "CP-NOT-IN-SCOPE", "confidence": 0.95})
    s = _session(lead, code)
    card = _mark(lead, code, s["id"], "card", "CP-ORG-01")
    n = _note(lead, code, s["id"], "fact", text="有制度", card_id=card["id"])
    _run()
    i = _item(n["id"])
    assert (i.checkpoint, i.checkpoint_by) == ("", "agent")                 # 不在清单里的当未挂点，不编造


def test_user_anchor_not_overwritten(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    seen = _fake(monkeypatch, {"checkpoint": "CP-OPS-02", "confidence": 0.9})
    s = _session(lead, code)
    _mark(lead, code, s["id"], "card", "CP-OPS-02")
    n1 = _note(lead, code, s["id"], "fact", text="顾问自己挂", checkpoint="CP-ORG-01")
    card = _mark(lead, code, s["id"], "card", "CP-ORG-01")
    n2 = _note(lead, code, s["id"], "fact", text="后来人改", card_id=card["id"])
    r = lead.post(f"{_base(code)}/sessions/{s['id']}/items/{n2['id']}/checkpoint",
                  json={"checkpoint": "CP-ORG-09", "rev": 0})
    assert r.status_code == 200
    _run()
    assert _item(n1["id"]).checkpoint_by == "user"                          # 顾问指定的不调 Agent
    i2 = _item(n2["id"])
    assert (i2.checkpoint, i2.checkpoint_by) == ("CP-ORG-09", "user")       # 人改过的不覆盖
    assert all("顾问自己挂" not in x["message"] for x in seen)


def test_gateway_error_keeps_default(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    _fake(monkeypatch, exc=gateway.GatewayError("down"))
    s = _session(lead, code)
    card = _mark(lead, code, s["id"], "card", "CP-ORG-01")
    n = _note(lead, code, s["id"], "fact", text="网关不可用时记的", card_id=card["id"])
    _run()
    i = _item(n["id"])
    assert (i.checkpoint, i.checkpoint_by) == ("CP-ORG-01", "default")


def test_strict_not_called(monkeypatch):
    seen = _fake(monkeypatch, {"checkpoint": "CP-1", "confidence": 0.9})
    code = _new_project("strict")
    lu = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, lu)
    try:
        s = _session(c, code, lead=lu[0])
        card = _mark(c, code, s["id"], "card", "CP-1")
        _note(c, code, s["id"], "fact", card_id=card["id"])
        _run()
        assert seen == []
    finally:
        c.__exit__(None, None, None)
