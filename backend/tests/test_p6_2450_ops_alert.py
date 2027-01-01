"""六期 #2450（v10 4480）：系统管理员收件箱的“告警”卡——接口 p95 超告警线、Prometheus 正在触发的告警；
恢复正常卡自动消失，业务角色看不到。角色授予批准即生效（owner_gate._apply_roles），没有待系统管理员执行的步骤。"""
from sqlalchemy import select

from app.core import metrics
from app.core.db import SessionLocal
from app.models import User
from app.project import my_tasks as mt
from app.services import gateway

from .conftest import create_user


def _user(*roles: str) -> User:
    name, *_ = create_user(roles)
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        db.expunge(u)
        return u


def _cards(u: User) -> list[mt.Task]:
    with SessionLocal() as db:
        return [t for t in mt.collect(db, u) if t.kind == "ops_alert"]


def _p95(monkeypatch, ms: int, count: int = 50) -> None:
    rows = [{"hour": f"{h:02d}:00", "ms": 100, "count": 50} for h in range(23)] + [{"hour": "23:00", "ms": ms, "count": count}]
    monkeypatch.setattr(metrics, "api_p95", lambda: rows)


def test_p95_over_threshold_gives_sys_admin_alert(monkeypatch):
    mt._PROM_CACHE.clear()
    u = _user("sys_admin")
    _p95(monkeypatch, 200)
    assert _cards(u) == []                                    # 正常：没有卡
    _p95(monkeypatch, 2500)
    [c] = _cards(u)
    assert c.title.startswith("告警") and "p95" in c.title and c.link == "/admin/status"
    assert c.group == "exception" and c.layer_on(__import__("datetime").date.today()) == "today"
    _p95(monkeypatch, 2500, count=3)                          # 请求太少不算（偶发慢请求不出卡）
    assert _cards(u) == []


def test_prometheus_firing_alerts_become_cards(monkeypatch):
    mt._PROM_CACHE.clear()
    _p95(monkeypatch, 100)
    monkeypatch.setattr(mt.get_settings(), "prometheus_url", "http://prometheus:9090")
    monkeypatch.setattr(gateway, "prometheus_alerts_json", lambda url: {"data": {"alerts": [
        {"state": "firing", "labels": {"alertname": "BackendDown", "severity": "critical"},
         "annotations": {"summary": "后端无响应"}, "activeAt": "2027-01-11T06:00:00Z"},
        {"state": "pending", "labels": {"alertname": "Slow"}, "annotations": {}}]}})
    [c] = _cards(_user("sys_admin"))
    assert "BackendDown" in c.title and "后端无响应" in c.situation


def test_prometheus_down_does_not_break_inbox(monkeypatch):
    mt._PROM_CACHE.clear()
    _p95(monkeypatch, 100)
    monkeypatch.setattr(mt.get_settings(), "prometheus_url", "http://prometheus:9090")

    def boom(url):
        raise OSError("down")
    monkeypatch.setattr(gateway, "prometheus_alerts_json", boom)
    assert _cards(_user("sys_admin")) == []


def test_alert_not_for_business_roles(monkeypatch):
    mt._PROM_CACHE.clear()
    _p95(monkeypatch, 9999)
    assert _cards(_user("project_lead")) == []
