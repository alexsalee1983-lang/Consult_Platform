"""六期 A192（#1435）：系统 · 运行状况补计数与小趋势。只用虚拟数据，不含客户原文。"""
from datetime import timedelta

from app.core import audit
from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import Job
from app.models.usage import LlmUsage

from .conftest import create_user, logged_in_client


def _seed() -> None:
    now = utcnow()
    with SessionLocal() as db:
        for d in (0, 0, 3):
            db.add(LlmUsage(at=now - timedelta(days=d), username="u_trend", level="light", model="m", status="ok"))
        db.add(LlmUsage(at=now - timedelta(days=9), username="u_trend", level="light", model="m", status="ok"))   # 窗外
        db.add(Job(kind="test.trend", status="failed", payload="{}", finished_at=now))
        db.commit()
        audit.record(db, actor="u_trend", action="llm.chat", result="blocked", kinds=["secret"])
        audit.record(db, actor="u_trend", action="kb.intake", result="blocked", reason="guard")
        audit.record(db, actor="u_trend", action="login", result="blocked", reason="locked")   # 不算机密级拦截
        db.commit()


def test_status_trend_counts_and_seven_days():
    c = logged_in_client(app, create_user(("sys_admin",)))
    try:
        before = c.get("/api/admin/status-trend").json()
        _seed()
        r = c.get("/api/admin/status-trend")
        assert r.status_code == 200
        d = r.json()
    finally:
        c.__exit__(None, None, None)
    assert len(d["days"]) == 7
    for k in ("llm_calls", "guard_blocks", "job_failed"):
        assert len(d[k]) == 7
    diff = lambda k, i: d[k][i] - before[k][i]   # noqa: E731
    assert diff("llm_calls", 6) == 2 and diff("llm_calls", 3) == 1 and sum(d["llm_calls"]) - sum(before["llm_calls"]) == 3
    assert diff("guard_blocks", 6) == 2
    assert diff("job_failed", 6) == 1
    assert set(d["queue"]) >= {"waiting", "alert"}
