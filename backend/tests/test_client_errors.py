"""前端错误上报（六期 A184，issue 1425）：只收类型、组件名、哈希、路由模板，计数进 Prometheus，不收原文。"""
from app.core import metrics
from app.main import app

from .conftest import create_user, logged_in_client


def _count(kind: str) -> float:
    return metrics.REGISTRY.get_sample_value("cp_client_errors_total", {"kind": kind}) or 0.0


def _client():
    return logged_in_client(app, create_user(("consultant",)))


def test_report_counts_by_kind():
    c = _client()
    try:
        before = _count("render")
        r = c.post("/api/client-errors", json={"kind": "render", "component": "DocEditor",
                                               "message_hash": "a1b2c3d4e5f60718", "route": "/project/:code/n3-report"})
        assert r.status_code == 204
        assert _count("render") == before + 1
    finally:
        c.__exit__(None, None, None)


def test_rejects_raw_text_and_unknown_fields_shape():
    """原文塞进字段（中文、空格、长串）一律 422，不计数。"""
    c = _client()
    try:
        before = _count("error")
        bad = [
            {"kind": "error", "message_hash": "BANK-A 口令 123", "route": "/my-tasks"},
            {"kind": "error", "message_hash": "a1b2c3d4", "route": "/project/BANK-A?q=客户原文"},
            {"kind": "error", "component": "客户 原文", "message_hash": "a1b2c3d4", "route": "/my-tasks"},
            {"kind": "oops", "message_hash": "a1b2c3d4", "route": "/my-tasks"},
        ]
        for body in bad:
            assert c.post("/api/client-errors", json=body).status_code == 422, body
        assert _count("error") == before
    finally:
        c.__exit__(None, None, None)


def test_requires_csrf():
    c = _client()
    try:
        token = c.headers.pop("X-CSRF-Token")
        r = c.post("/api/client-errors", json={"kind": "error", "message_hash": "a1b2c3d4", "route": "/my-tasks"})
        assert r.status_code == 403
        c.headers["X-CSRF-Token"] = token
    finally:
        c.__exit__(None, None, None)
