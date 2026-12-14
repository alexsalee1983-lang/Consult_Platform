"""A196（#1440）后端样板合一：时区补齐只有一份、业务异常统一基类与统一处理器。"""
import ast
import pathlib
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.db import aware
from app.core.errors import ServiceError, service_error_handler
from app.project.intake import IntakeError
from app.project.cards import CardError
from app.project.client_requests import RequestError

APP = pathlib.Path(__file__).resolve().parents[1] / "app"


def test_aware_fills_utc_only_when_naive() -> None:
    assert aware(None) is None
    naive = datetime(2026, 12, 1, 8, 0)
    assert aware(naive) == naive.replace(tzinfo=timezone.utc)
    east8 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone(timedelta(hours=8)))
    assert aware(east8) is east8   # 已带时区原样返回，不换算


def test_no_local_aware_copies_left() -> None:
    """结构守卫：补时区函数全仓只在 core/db.py 一份（basis_lock、kb_impact 的 _utc 另做换算到 UTC，保留）。"""
    left = []
    for p in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(node, ast.FunctionDef) and node.name in {"_aware", "aware", "_as_aware"} and p.name != "db.py":
                left.append(f"{p.relative_to(APP)}:{node.name}")
    assert left == []


def test_service_errors_keep_old_shape() -> None:
    e = CardError(409, {"code": "x"})
    assert isinstance(e, ServiceError) and isinstance(e, ValueError)   # 原先继承 ValueError 的保留
    assert (e.status, e.detail, str(e)) == (409, {"code": "x"}, "被拒绝")
    i = IntakeError(422, "不收")
    assert isinstance(i, ServiceError) and not isinstance(i, ValueError)
    assert (i.status, i.detail, str(i)) == (422, "不收", "不收")
    assert issubclass(RequestError, ServiceError)


def test_uncaught_service_error_returns_its_status_not_500() -> None:
    app = FastAPI()
    app.add_exception_handler(ServiceError, service_error_handler)

    @app.get("/boom")
    def boom() -> None:
        raise CardError(409, {"reason": "冲突"})

    r = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert r.status_code == 409 and r.json() == {"detail": {"reason": "冲突"}}


def test_main_app_registers_service_error_handler() -> None:
    from app.main import app
    assert ServiceError in app.exception_handlers


def test_no_local_is_manager_copies_left() -> None:
    """结构守卫（CQ-05）：项目经理判断只在 core/permissions.is_manager 一份，各模块不再自写 _is_manager。"""
    left = [f"{p.relative_to(APP)}" for p in APP.rglob("*.py")
            for node in ast.walk(ast.parse(p.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef) and node.name == "_is_manager"]
    assert left == []


def test_require_manager_audits_and_raises_given_error() -> None:
    import pytest
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.core.permissions import is_manager, require_manager
    from app.models import AuditLog, User

    from .conftest import create_user
    from .test_runs import _new_project

    code = _new_project()
    pm, member = create_user(("consultant",), {code: "manager"}), create_user(("consultant",), {code: "member"})
    with SessionLocal() as db:
        from app.models import Project
        p = db.scalar(select(Project).where(Project.code == code))
        u_pm = db.scalar(select(User).where(User.username == pm[0]))
        u_m = db.scalar(select(User).where(User.username == member[0]))
        assert is_manager(db, p, u_pm) and not is_manager(db, p, u_m)
        require_manager(db, u_pm, p, "不会抛", err=CardError, action="run.start")   # 项目经理放行、不记审计
        with pytest.raises(CardError) as e:
            require_manager(db, u_m, p, "只有项目经理能做", err=CardError, action="run.start", commit=True)
        assert (e.value.status, e.value.detail) == (403, "只有项目经理能做")
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "run.start")).all()
        assert [(r.actor, r.result) for r in rows] == [(member[0], "denied")]


def test_run_start_by_member_now_audited() -> None:
    """api/runs 原先拒绝成员重跑不记审计，统一后记 denied（CQ-05 统一审计）。"""
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.main import app
    from app.models import AuditLog

    from .conftest import create_user, logged_in_client
    from .test_runs import _new_project

    code = _new_project()
    account = create_user(("consultant",), {code: "member"})
    with logged_in_client(app, account) as c:
        assert c.post(f"/api/projects/{code}/runs").status_code == 403
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "run.start")).all()
        assert [(r.result, r.actor) for r in rows] == [("denied", account[0])]


def test_job_handler_with_db_opens_and_closes_session(monkeypatch) -> None:
    """CQ-06：jobs.handler(kind, with_db=True) 由框架开关会话并注入 db；对外仍是 fn(payload, ctx)，可直接调用。"""
    from app.core import db as core_db
    from app.services import jobs

    opened: list[str] = []

    class FakeSession:
        def __enter__(self):
            opened.append("open")
            return self

        def __exit__(self, *exc):
            opened.append("close")
            return False

    monkeypatch.setattr(core_db, "SessionLocal", FakeSession)
    seen = {}
    kind = "a196.test.with_db"
    monkeypatch.setattr(jobs, "_handlers", dict(jobs._handlers))

    @jobs.handler(kind, with_db=True)
    def _job(db, payload: dict, ctx) -> None:
        seen.update(db=db, payload=payload, ctx=ctx)

    _job({"x": 1}, None)
    assert isinstance(seen["db"], FakeSession) and seen["payload"] == {"x": 1} and seen["ctx"] is None
    assert opened == ["open", "close"]
    assert jobs._handlers[kind] is _job
    jobs.validate_handlers()                       # 签名仍符合 fn(payload, ctx)


def test_simple_jobs_use_with_db_handler() -> None:
    """CQ-06：开场只有“开会话”样板的处理器改用 with_db=True，不再自己 with SessionLocal()。"""
    simple = ["kb/agent_review.py", "kb/agent_sample.py", "kb/basis_downgrade.py", "kb/candidate.py",
              "kb/control_link.py", "kb/ingest_run.py", "kb/reconfirm_agent.py", "kb/revision_monthly.py",
              "kb/trial_calibration.py", "project/extraction_trigger.py", "kb/month_plan.py"]
    left = []
    for rel in simple:
        for node in ast.walk(ast.parse((APP / rel).read_text(encoding="utf-8"))):
            if isinstance(node, ast.FunctionDef) and node.name == "_job" and "SessionLocal" in ast.unparse(node):
                left.append(rel)
    assert left == []
