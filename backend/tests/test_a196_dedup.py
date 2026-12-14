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
            if isinstance(node, ast.FunctionDef) and node.name in {"_aware", "aware"} and p.name != "db.py":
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
