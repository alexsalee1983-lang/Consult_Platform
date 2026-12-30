"""六期 #2448（60-v10 auditlog）：事件表快捷分段（机密级命中 / 规则变更 / 删除）与“共 N 条”计数，只给元数据不含原文。"""
from app.core import audit
from app.core.db import SessionLocal
from app.main import app

from .conftest import create_user, logged_in_client


def _rec(action: str, result: str = "allowed", **kw) -> None:
    with SessionLocal() as db:
        audit.record(db, actor="t2448", action=action, result=result, **kw)


def test_seg_filters_and_count():
    c = logged_in_client(app, create_user(("security_auditor",)))
    try:
        _rec("guard.check", result="blocked", kinds=["ip_plan"], length=412)
        _rec("config.rules.propose")
        _rec("kb.rule_change")
        _rec("project.deletion.request", project_code="BANK-A")
        _rec("disposal.confirm", project_code="BANK-A")
        _rec("kb.entry_view")
        q = {"actor": "t2448"}
        assert c.get("/api/audit/count", params=q).json() == {"total": 6}
        got = {s: [r["action"] for r in c.get("/api/audit", params={**q, "seg": s}).json()]
               for s in ("guard", "rules", "delete")}
        assert got["guard"] == ["guard.check"]
        assert sorted(got["rules"]) == ["config.rules.propose", "kb.rule_change"]
        assert sorted(got["delete"]) == ["disposal.confirm", "project.deletion.request"]
        assert c.get("/api/audit/count", params={**q, "seg": "delete"}).json() == {"total": 2}
        assert c.get("/api/audit", params={**q, "seg": "bogus"}).status_code == 422
    finally:
        c.__exit__(None, None, None)


def test_count_auditor_only():
    c = logged_in_client(app, create_user(("consultant",)))
    try:
        assert c.get("/api/audit/count").status_code == 403
    finally:
        c.__exit__(None, None, None)
