"""#1388（#1124 渗透 ZAP 低危）：直连后端 8000 端口时也带 X-Content-Type-Options: nosniff。

经前端 nginx 访问时由 nginx 统一加（frontend/nginx/app.inc），nginx 隐藏上游同名头，避免重复。
"""
from fastapi.testclient import TestClient

from app.main import app

from .conftest import logged_in_client, create_user


def test_nosniff_on_public_health():
    with TestClient(app) as c:
        r = c.get("/api/health")
    assert r.headers.get("x-content-type-options") == "nosniff"


def test_nosniff_on_unauthenticated_404_and_401():
    with TestClient(app) as c:
        for path in ("/api/projects", "/api/no-such-route"):
            r = c.get(path)
            assert r.status_code in (401, 404)
            assert r.headers.get("x-content-type-options") == "nosniff", path


def test_nosniff_on_authenticated_json():
    name = create_user(("consultant",))
    with logged_in_client(app, name) as c:
        r = c.get("/api/auth/me")
    assert r.status_code == 200
    assert r.headers.get_list("x-content-type-options") == ["nosniff"]
