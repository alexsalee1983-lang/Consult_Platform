"""六期 #2009（60-v10 auditlog）：审计日志“近 7 天事件 · 按类别”——四类按北京时间逐日计数，只给计数不含原文。"""
from app.core import audit
from app.core.db import SessionLocal
from app.main import app

from .conftest import create_user, logged_in_client


def _rec(action: str, result: str = "allowed", **kw) -> None:
    with SessionLocal() as db:
        audit.record(db, actor="t2009", action=action, result=result, **kw)


def test_trend_counts_four_categories_today():
    c = logged_in_client(app, create_user(("security_auditor",)))
    try:
        base = c.get("/api/audit/trend").json()
        _rec("auth.login")
        _rec("project.read", result="denied", project_code="BANK-A")
        _rec("llm.call")
        _rec("llm.call")
        _rec("guard.check", result="blocked", kinds=["ip_plan"])
        _rec("config.rules.propose")
        _rec("project.deletion.request", project_code="BANK-A")
        _rec("kb.entry_view")  # 不属于四类
        r = c.get("/api/audit/trend")
        assert r.status_code == 200
        d = r.json()
        assert len(d["days"]) == 7
        names = [s["key"] for s in d["series"]]
        assert names == ["auth", "llm", "guard", "rules"]
        delta = {s["key"]: s["values"][-1] - b["values"][-1] for s, b in zip(d["series"], base["series"])}
        assert delta == {"auth": 2, "llm": 2, "guard": 1, "rules": 2}
        assert all(len(s["values"]) == 7 for s in d["series"])
        assert "detail" not in r.text
    finally:
        c.__exit__(None, None, None)
