"""六期 #1769：总成附录 F.12 第 3 条——旧访谈纪要只读标“v3.5 前纪要”+“从旧纪要整理要点”一次性按钮。

evidences kind=interview 且 content 非空的旧纪要在场次页只读列出；项目仍在调研段时可点一次“从旧纪要整理要点”：
平台建一场“要点待确认”的场次（标记条目 kind=legacy 记纪要编号，不新增表），走 jobs.enqueue() 经 agents/call.py
调调研访谈 Agent（模式 F，notes.points），产出 draft 要点进收工确认；用过即不能再点。不自动拆要点。虚拟客户数据。
"""
from sqlalchemy import select

from app.agents import call
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Evidence, Meeting, Project, ResearchPoint
from app.project import research
from app.schemas import PHASES
from app.services import gateway, jobs

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_onsite_research_1585 import _base, proj  # noqa: F401

MINUTES = "信息科技部 SOC 主管介绍：白班 6 人，夜间无人值守；没有成文的告警分级标准。"


def _fake(monkeypatch, data=None, exc: Exception | None = None, demo: bool = False) -> list[dict]:
    seen: list[dict] = []

    def fake(db, code, message, **kw):
        seen.append({"code": code, "message": message, **kw})
        if exc is not None:
            raise exc
        return call.Result(completion=type("C", (), {"demo": demo})(), data=data, version="v", level="standard")

    monkeypatch.setattr(call, "call", fake)
    return seen


def _setup(code: str, phase: str = "调研", content: str = MINUTES) -> str:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.phase = PHASES.index(phase)
        n = db.scalar(select(Evidence).where(Evidence.project_id == p.id, Evidence.kind == "interview")
                      .order_by(Evidence.seq.desc()).limit(1))
        seq = (n.seq if n else 0) + 1
        ev = Evidence(project_id=p.id, code=f"I-{seq:02d}", kind="interview", seq=seq, title="SOC 主管访谈",
                      interviewee_role="信息科技部 SOC 主管", content=content, char_count=len(content),
                      created_by="tester")
        db.add(ev)
        db.commit()
        return ev.code


def _run() -> None:
    with SessionLocal() as db:
        while jobs.run_once(db, "test-worker", kinds=[research.LEGACY_JOB]):
            pass


def _legacy(c, code: str) -> dict:
    r = c.get(f"{_base(code)}/sessions")
    assert r.status_code == 200, r.text
    return r.json()["legacy"]


def test_legacy_listed_readonly_with_button(proj):  # noqa: F811
    code, lead, *_ = proj
    ev = _setup(code)
    _setup(code, content="")                                   # 正文为空的不列
    lg = _legacy(lead, code)
    assert lg["label"] == "v3.5 前纪要" and lg["can_points"] is True
    assert [i["code"] for i in lg["items"]] == [ev]
    it = lg["items"][0]
    assert it["content"] == MINUTES and it["role"] == "信息科技部 SOC 主管" and it["used_session"] is None


def test_points_once_drafts_into_confirm(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    ev = _setup(code)
    seen = _fake(monkeypatch, {"points": [
        {"statement": "白班 6 人，夜间无人值守", "checkpoint": "CP-OPS-02", "kind": "fact"},
        {"statement": "没有成文的告警分级标准", "checkpoint": "CP-NOT-IN-SCOPE", "kind": "gap"},
        {"statement": "", "checkpoint": "CP-OPS-02", "kind": "fact"}]})
    monkeypatch.setattr(research, "scope_checkpoints", lambda db, p: ["CP-OPS-02", "CP-ORG-01"])
    r = lead.post(f"{_base(code)}/legacy/{ev}/points")
    assert r.status_code == 202, r.text
    sid = r.json()["session"]["id"]
    assert r.json()["session"]["status"] == "points_pending"
    assert _legacy(lead, code)["items"][0]["used_session"] == sid            # 用过即隐藏按钮
    assert lead.post(f"{_base(code)}/legacy/{ev}/points").status_code == 409
    _run()
    assert seen[0]["code"] == "research-interview" and "模式 F" in seen[0]["extra"] and "notes.points" in seen[0]["extra"]
    assert "夜间无人值守" in seen[0]["message"] and "CP-OPS-02" in seen[0]["message"]
    pts = lead.get(f"{_base(code)}/points", params={"session": sid, "status": "draft"}).json()
    assert pts["pending"] == 2
    got = sorted((p["statement"], p["checkpoint"], p["kind"], p["agent_made"]) for g in pts["groups"] for p in g["points"])
    assert got == [("没有成文的告警分级标准", "", "gap", True), ("白班 6 人，夜间无人值守", "CP-OPS-02", "fact", True)]
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == research.LEGACY_ACTION)
                       .order_by(AuditLog.id.desc())).first()
        assert a is not None and "无人值守" not in (a.detail or "")          # 红线 4：不记原文


def test_agent_error_restores_button(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    ev = _setup(code)
    _fake(monkeypatch, exc=gateway.GatewayError("down"))
    r = lead.post(f"{_base(code)}/legacy/{ev}/points")
    assert r.status_code == 202, r.text
    sid = r.json()["session"]["id"]
    _run()
    assert _legacy(lead, code)["items"][0]["used_session"] is None          # 没整理成：可再点
    with SessionLocal() as db:
        assert db.get(Meeting, sid) is None
        assert not [x for x in db.scalars(select(ResearchPoint)) if sid in (x.sessions or [])]


def test_unexpected_error_also_restores_button(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    ev = _setup(code)
    _fake(monkeypatch, exc=RuntimeError("db down"))
    r = lead.post(f"{_base(code)}/legacy/{ev}/points")
    assert r.status_code == 202, r.text
    sid = r.json()["session"]["id"]
    _run()
    assert _legacy(lead, code)["items"][0]["used_session"] is None
    with SessionLocal() as db:
        assert db.get(Meeting, sid) is None


def test_demo_does_not_split(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    ev = _setup(code)
    _fake(monkeypatch, {"points": [{"statement": "x", "checkpoint": "", "kind": "fact"}]}, demo=True)
    lead.post(f"{_base(code)}/legacy/{ev}/points")
    _run()
    assert _legacy(lead, code)["items"][0]["used_session"] is None          # 不自动拆要点


def test_not_in_research_phase(proj, monkeypatch):  # noqa: F811
    code, lead, *_ = proj
    ev = _setup(code, phase="分析")
    lg = _legacy(lead, code)
    assert lg["can_points"] is False and lg["items"][0]["code"] == ev       # 只读仍显示
    assert lead.post(f"{_base(code)}/legacy/{ev}/points").status_code == 409


def test_non_member_404_and_unknown(proj):  # noqa: F811
    code, lead, *_ = proj
    ev = _setup(code)
    assert lead.post(f"{_base(code)}/legacy/I-99/points").status_code == 404
    other = _new_project()
    with logged_in_client(app, create_user(("consultant",), {other: "member"})) as c:
        assert c.post(f"{_base(code)}/legacy/{ev}/points").status_code == 404
