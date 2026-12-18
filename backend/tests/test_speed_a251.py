"""六期 A251（#1608，总成 2.7 第 3、6 条）：页面主接口 ETag / 304，前端慢交互上报计数进指标看板“速度”块。"""
from app.core import metrics
from app.main import app

from .conftest import create_user, logged_in_client


def _client(roles=("consultant",)):
    return logged_in_client(app, create_user(roles))


def test_get_json_has_etag_and_304_when_unchanged():
    c = _client()
    try:
        r = c.get("/api/auth/me")
        assert r.status_code == 200
        tag = r.headers.get("etag")
        assert tag and tag.startswith('"') and tag.endswith('"')
        assert "no-cache" in r.headers.get("cache-control", "")   # 浏览器每次都回源校验，不会用过期数据
        r2 = c.get("/api/auth/me", headers={"If-None-Match": tag})
        assert r2.status_code == 304
        assert r2.content == b""
        assert r2.headers.get("etag") == tag
        assert c.get("/api/auth/me", headers={"If-None-Match": '"stale"'}).status_code == 200
        assert c.get("/api/auth/me", headers={"If-None-Match": f'"x", {tag}'}).status_code == 304
    finally:
        c.__exit__(None, None, None)


def test_no_etag_on_writes_errors_and_no_store():
    c = _client()
    try:
        r = c.post("/api/client-errors", json={"kind": "render", "message_hash": "a1b2c3d4", "route": "/my-tasks"})
        assert r.status_code == 204 and "etag" not in r.headers
        r = c.get("/api/projects/NO-SUCH-PROJ")
        assert r.status_code == 404 and "etag" not in r.headers
    finally:
        c.__exit__(None, None, None)


def _perf(route: str, slow: bool) -> float:
    name = "cp_client_slow_interactions_total" if slow else "cp_client_interactions_total"
    return metrics.REGISTRY.get_sample_value(name, {"route": route}) or 0.0


def test_client_perf_counts_slow_interactions():
    c = _client()
    try:
        route = "/project/:code/research"
        before_all, before_slow = _perf(route, False), _perf(route, True)
        for ms in (40, 99, 100, 101, 900):
            r = c.post("/api/client-perf", json={"route": route, "action": "click", "ms": ms})
            assert r.status_code == 204, r.text
        assert _perf(route, False) == before_all + 5
        assert _perf(route, True) == before_slow + 2   # 慢于 100ms 才算慢
    finally:
        c.__exit__(None, None, None)


def test_client_perf_rejects_content():
    """红线 4：只收路由模板、动作类型、耗时；原文、查询串、未知动作一律 422。"""
    c = _client()
    try:
        bad = [
            {"route": "/project/BANK-A?q=客户原文", "action": "click", "ms": 120},
            {"route": "/my-tasks", "action": "点了 BANK-A 口令", "ms": 120},
            {"route": "/my-tasks", "action": "click", "ms": -1},
            {"route": "/my-tasks", "action": "click", "ms": 120, "text": "原文"},
        ]
        for body in bad:
            assert c.post("/api/client-perf", json=body).status_code == 422, body
    finally:
        c.__exit__(None, None, None)


def test_indicators_speed_block():
    lead = _client(("project_lead",))
    try:
        route = "/kb/panorama"
        for ms in (30, 250, 400):
            assert lead.post("/api/client-perf", json={"route": route, "action": "nav", "ms": ms}).status_code == 204
        sp = lead.get("/api/indicators").json()["speed"]
        assert sp["threshold_ms"] == 100
        assert sp["total"] >= 3 and sp["slow"] >= 2
        row = next(x for x in sp["pages"] if x["route"] == route)
        assert row["slow"] >= 2 and row["total"] >= 3
    finally:
        lead.__exit__(None, None, None)
