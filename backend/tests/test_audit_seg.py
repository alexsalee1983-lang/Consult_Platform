"""六期 #2448（60-v10 auditlog）：事件表标题条“共 N 条”计数，与列表同筛选（含快捷分段的 action 前缀），只给计数不含原文。"""
from app.core import audit
from app.core.db import SessionLocal
from app.main import app

from .conftest import create_user, logged_in_client


def _rec(action: str, result: str = "allowed", **kw) -> None:
    with SessionLocal() as db:
        audit.record(db, actor="t2448", action=action, result=result, **kw)


def test_count_follows_filters():
    c = logged_in_client(app, create_user(("security_auditor",)))
    try:
        _rec("guard.check", result="blocked", kinds=["ip_plan"], length=412)
        _rec("config.rules.propose")
        _rec("project.deletion.request", project_code="BANK-A")
        _rec("project.deletion.confirm", project_code="BANK-A")
        _rec("kb.entry_view")
        q = {"actor": "t2448"}
        assert c.get("/api/audit/count", params=q).json() == {"total": 5}
        for action, n in (("guard.", 1), ("config.", 1), ("project.deletion.", 2)):
            got = c.get("/api/audit/count", params={**q, "action": action}).json()
            assert got == {"total": n}
            assert len(c.get("/api/audit", params={**q, "action": action}).json()) == n
        assert c.get("/api/audit/count", params={**q, "result": "blocked"}).json() == {"total": 1}
    finally:
        c.__exit__(None, None, None)


def test_count_auditor_only():
    c = logged_in_client(app, create_user(("consultant",)))
    try:
        assert c.get("/api/audit/count").status_code == 403
    finally:
        c.__exit__(None, None, None)
