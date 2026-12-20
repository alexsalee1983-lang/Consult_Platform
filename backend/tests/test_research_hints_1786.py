"""六期 #1786（总成 5.12.8）：场次会上 Agent 提示栏追问建议接口。

GET /research/sessions/{mid}/hints：调研访谈 Agent 经 agents/call.py → gateway 按本场最近几条速记给 ≤3 条追问建议；
只出建议，不写记录、不改状态；严格保护项目拒绝；模型不可用按 F.3 返回 unavailable（前端显示排队）；审计不记原文。虚拟客户数据。
"""
import pytest
from sqlalchemy import func, select

from app.agents import call
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Meeting, MeetingItem
from app.project import research
from app.services import gateway

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_onsite_research_1585 import _base, _mark, _note, _session, proj  # noqa: F401


@pytest.fixture(autouse=True)
def _no_anchor_jobs(monkeypatch):
    """速记不排实时挂点任务：提示栏不依赖挂点，也不给别的测试留下待跑任务。"""
    monkeypatch.setattr(research.jobs, "enqueue", lambda *a, **k: None)


def _fake(monkeypatch, data=None, exc: Exception | None = None) -> list[dict]:
    seen: list[dict] = []

    def fake(db, code, message, **kw):
        seen.append({"code": code, "message": message, **kw})
        if exc is not None:
            raise exc
        return call.Result(completion=type("C", (), {"demo": False})(), data=data, version="v", level="standard")

    monkeypatch.setattr(call, "call", fake)
    return seen


def _hints(c, code: str, mid: int, status: int = 200) -> dict:
    r = c.get(f"{_base(code)}/sessions/{mid}/hints")
    assert r.status_code == status, r.text
    return r.json()


def _snapshot(mid: int) -> tuple:
    with SessionLocal() as db:
        m = db.get(Meeting, mid)
        items = db.scalars(select(MeetingItem).where(MeetingItem.meeting_id == mid).order_by(MeetingItem.id)).all()
        return m.status, [(i.id, i.checkpoint, i.checkpoint_by, i.rev, i.value, i.result) for i in items]


def test_hints_from_recent_notes(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    seen = _fake(monkeypatch, {"hints": [
        {"question": "最近一次变更是谁审批的，留了什么记录？", "checkpoint": "CP-OPS-02"},
        {"question": "夜班交接怎么做？", "checkpoint": "CP-不存在"},
        {"question": "备份恢复演练多久做一次？"},
        {"question": "第四条应被截掉"},
    ]})
    s = _session(lead, code)
    _mark(lead, code, s["id"], "card", "CP-OPS-02")
    for k in range(7):
        _note(lead, code, s["id"], "fact", text=f"速记第{k}条：变更走邮件审批")
    before = _snapshot(s["id"])
    out = _hints(lead, code, s["id"])
    assert out["state"] == "ok"
    assert [h["text"] for h in out["hints"]] == ["最近一次变更是谁审批的，留了什么记录？", "夜班交接怎么做？",
                                                 "备份恢复演练多久做一次？"]
    assert [h["checkpoint"] for h in out["hints"]] == ["CP-OPS-02", "", ""]   # 不在候选里的检查点不带
    assert seen[0]["code"] == "research-interview" and "追问" in seen[0]["extra"]
    msg = seen[0]["message"]
    assert "速记第6条" in msg and "速记第2条" in msg and "速记第1条" not in msg   # 只带最近 5 条
    assert _snapshot(s["id"]) == before                                     # 不写记录、不改状态
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == research.HINTS_ACTION)
                       .order_by(AuditLog.id.desc())).first()
        assert a is not None and a.result == "ok"
        assert "变更" not in (a.detail or "") and "审批" not in (a.detail or "")   # 红线 4


def test_hints_guard_filters_output(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    _fake(monkeypatch, {"hints": [{"question": "管理员口令是 Passw0rd!2026 吗？"}, {"question": "谁负责复核？"}]})
    s = _session(lead, code)
    _note(lead, code, s["id"], "fact", text="复核靠人工")
    out = _hints(lead, code, s["id"])
    assert [h["text"] for h in out["hints"]] == ["谁负责复核？"]


def test_no_notes_or_not_live_no_call(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    seen = _fake(monkeypatch, {"hints": [{"question": "x"}]})
    s = _session(lead, code)
    assert _hints(lead, code, s["id"]) == {"state": "empty", "hints": []}
    p = _session(lead, code, start=False)
    assert _hints(lead, code, p["id"]) == {"state": "not_live", "hints": []}
    assert seen == []


def test_model_unavailable_degrades(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    _fake(monkeypatch, exc=gateway.ModelUnavailable("down"))
    s = _session(lead, code)
    _note(lead, code, s["id"], "fact", text="网关不可用时记的")
    assert _hints(lead, code, s["id"]) == {"state": "unavailable", "hints": []}
    _fake(monkeypatch, exc=gateway.GatewayError("boom"))
    assert _hints(lead, code, s["id"]) == {"state": "error", "hints": []}


def test_already_unavailable_skips_call(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    seen = _fake(monkeypatch, {"hints": [{"question": "x"}]})
    s = _session(lead, code)
    _note(lead, code, s["id"], "fact", text="已判不可用")
    monkeypatch.setattr(gateway, "unavailable", lambda probe=True: True)
    assert _hints(lead, code, s["id"])["state"] == "unavailable"
    assert seen == []


def test_strict_refused(monkeypatch):
    seen = _fake(monkeypatch, {"hints": [{"question": "x"}]})
    code = _new_project("strict")
    lu = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, lu)
    try:
        s = _session(c, code, lead=lu[0])
        r = c.get(f"{_base(code)}/sessions/{s['id']}/hints")
        assert r.status_code == 409 and "严格保护" in r.json()["detail"]
        assert seen == []
    finally:
        c.__exit__(None, None, None)


def test_non_member_404(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    _fake(monkeypatch, {"hints": []})
    s = _session(lead, code)
    other = logged_in_client(app, create_user(("consultant",), {}))
    try:
        assert other.get(f"{_base(code)}/sessions/{s['id']}/hints").status_code == 404
        other_code = _new_project()
        with SessionLocal() as db:
            n = db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == research.HINTS_ACTION))
        assert lead.get(f"{_base(other_code)}/sessions/{s['id']}/hints").status_code == 404
        with SessionLocal() as db:
            assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == research.HINTS_ACTION)) == n
    finally:
        other.__exit__(None, None, None)
