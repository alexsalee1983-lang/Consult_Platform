"""六期 G12（#1427）：版本自证（/api/version，BS28）与运行状况页正在触发的告警（/api/admin/alerts，BS29）。
按路由 p95 告警规则本身用 promtool 单测（deploy/monitoring/prometheus/alerts_test.yml，CI compose 监控一步跑）。"""
from pathlib import Path

import httpx
import pytest
import yaml

from app.api import health
from app.core.config import get_settings
from app.main import app

from .conftest import create_user, logged_in_client

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def client_of():
    opened = []

    def _make(roles):
        c = logged_in_client(app, create_user(roles))
        opened.append(c)
        return c

    yield _make
    for c in opened:
        c.__exit__(None, None, None)


# ---- 版本自证 ----


def test_version_without_build_file_is_dev(client_of, monkeypatch, tmp_path):
    monkeypatch.setattr(health, "VERSION_FILE", tmp_path / "VERSION")
    health.build_version.cache_clear()
    try:
        r = client_of(("consultant",)).get("/api/version")
    finally:
        health.build_version.cache_clear()
    assert r.status_code == 200
    assert r.json() == {"sha": "dev", "built_at": ""}


def test_version_reads_build_file(client_of, monkeypatch, tmp_path):
    f = tmp_path / "VERSION"
    f.write_text("abc1234\n2026-12-13T08:00:00Z\n", encoding="utf-8")
    monkeypatch.setattr(health, "VERSION_FILE", f)
    health.build_version.cache_clear()
    try:
        r = client_of(("consultant",)).get("/api/version")
    finally:
        health.build_version.cache_clear()
    assert r.json() == {"sha": "abc1234", "built_at": "2026-12-13T08:00:00Z"}


def test_version_file_path_matches_dockerfile():
    """Dockerfile 写 /srv/VERSION，代码在 /srv/app：两边路径要对上。"""
    df = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    # printf 的换行转义要原样写成反斜杠 n；写成真实换行会让 Dockerfile 语法错、镜像构建失败（PR #1456 CI upgrade 红）
    assert r"RUN printf '%s\n%s\n'" in df
    assert "ARG GIT_SHA" in df and "> /srv/VERSION" in df
    assert health.VERSION_FILE.parent == Path(health.__file__).resolve().parents[2]
    assert "ARG GIT_SHA" in (ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    for svc in ("backend", "worker", "frontend"):
        assert "GIT_SHA" in compose["services"][svc]["build"]["args"], svc


# ---- 正在触发的告警 ----


def _prom(payload: dict):
    def get(url, **kw):
        assert url == "http://prometheus:9090/api/v1/alerts"
        assert kw.get("trust_env") is False   # 内部网络，不走代理
        return httpx.Response(200, json=payload, request=httpx.Request("GET", url))
    return get


def test_alerts_not_configured(client_of, monkeypatch):
    monkeypatch.setattr(get_settings(), "prometheus_url", "")
    r = client_of(("sys_admin",)).get("/api/admin/alerts")
    assert r.json() == {"configured": False, "available": False, "alerts": []}


def test_alerts_lists_firing_only_with_route(client_of, monkeypatch):
    monkeypatch.setattr(get_settings(), "prometheus_url", "http://prometheus:9090/")
    monkeypatch.setattr(httpx, "get", _prom({"status": "success", "data": {"alerts": [
        {"labels": {"alertname": "单个接口变慢", "severity": "warning", "route": "/api/my-tasks", "instance": "backend:9100"},
         "annotations": {"summary": "某个接口 p95 超过 3 秒"}, "state": "firing", "activeAt": "2026-12-13T08:00:00Z"},
        {"labels": {"alertname": "后端不可用", "severity": "critical"}, "annotations": {"summary": "s"},
         "state": "firing", "activeAt": "2026-12-13T08:01:00Z"},
        {"labels": {"alertname": "任务积压", "severity": "warning"}, "annotations": {}, "state": "pending"},
    ]}}))
    body = client_of(("sys_admin",)).get("/api/admin/alerts").json()
    assert body["configured"] and body["available"]
    assert [a["name"] for a in body["alerts"]] == ["后端不可用", "单个接口变慢"]   # 严重的排前，pending 不算
    assert body["alerts"][1]["labels"] == {"route": "/api/my-tasks"}             # 只带白名单标签，不带 instance
    assert body["alerts"][1]["summary"] == "某个接口 p95 超过 3 秒"


def test_alerts_prometheus_down_is_not_500(client_of, monkeypatch):
    monkeypatch.setattr(get_settings(), "prometheus_url", "http://prometheus:9090")

    def boom(url, **kw):
        raise httpx.ConnectError("x")
    monkeypatch.setattr(httpx, "get", boom)
    r = client_of(("sys_admin",)).get("/api/admin/alerts")
    assert r.status_code == 200
    assert r.json() == {"configured": True, "available": False, "error": "ConnectError", "alerts": []}


def test_alerts_admin_only(client_of):
    assert client_of(("consultant",)).get("/api/admin/alerts").status_code == 403


# ---- 告警规则：按路由 p95，替代全站合并 p95 ----


def test_latency_alert_is_per_route():
    rules = yaml.safe_load((ROOT / "deploy/monitoring/prometheus/alerts.yml").read_text(encoding="utf-8"))
    by_name = {r["alert"]: r for g in rules["groups"] for r in g["rules"]}
    assert "接口变慢" not in by_name   # 全站合并的 p95 会被大量快接口稀释，已替换
    r = by_name["单个接口变慢"]
    assert "sum by (le, route)" in r["expr"] and "> 3" in r["expr"]
    assert "{{ $labels.route }}" in r["annotations"]["summary"]
    tests = yaml.safe_load((ROOT / "deploy/monitoring/prometheus/alerts_test.yml").read_text(encoding="utf-8"))
    assert tests["rule_files"] == ["alerts.yml"]
