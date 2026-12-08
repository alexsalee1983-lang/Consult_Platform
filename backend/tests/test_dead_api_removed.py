"""六期 #913（#910 第 6 项）：只剩测试引用的老接口与兼容层下线，登录后访问一律 404。"""
import pytest

from app.main import app

from .conftest import create_user, logged_in_client

GONE = [
    ("GET", "/api/workbench"),
    ("GET", "/api/kb/practice-queue"),
    ("POST", "/api/kb/practice-queue/decide"),
    ("GET", "/api/kb/practice-queue/stats"),
    ("GET", "/api/expert-bench/templates"),
    ("POST", "/api/expert-bench/fill"),
    ("GET", "/api/extraction/stats"),
]


@pytest.mark.parametrize(("method", "path"), GONE)
def test_removed_endpoints_404(method: str, path: str) -> None:
    user = create_user(("consultant", "project_lead", "knowledge_expert", "knowledge_admin"))
    with logged_in_client(app, user) as c:
        r = c.request(method, path, json={} if method == "POST" else None)
    assert r.status_code in (404, 405), (path, r.status_code)
    assert not any(getattr(rt, "path", None) == path for rt in app.routes), path
