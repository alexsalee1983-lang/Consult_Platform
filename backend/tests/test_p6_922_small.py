"""六期 #922 小项（#910 第 14 项）：网关排队超过阈值的例外卡给系统管理员（总成 2.3）；投料箱可勾
“我觉得可以推荐为黄金样例”（决定 10、A96、B61）。去标识周汇总卡是前端（tasks/deidWeekly.test.jsx）。"""
import threading
import time

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import KbUpload, User
from app.project import my_tasks as mt
from app.services import gateway, jobs, storage

from .conftest import create_user, logged_in_client
from .kb_samples import SOC_MD

# ---- 网关排队统计 ----


def test_gate_reports_waiting_count_and_oldest_wait():
    g = gateway.PriorityGate(1)
    assert g.stats() == (0, 0.0)
    g.acquire("chat")
    t = threading.Thread(target=lambda: (g.acquire("kb"), g.release()))
    t.start()
    for _ in range(100):
        if g.stats()[0]:
            break
        time.sleep(0.01)
    time.sleep(0.05)
    waiting, oldest = g.stats()
    assert waiting == 1 and oldest > 0
    g.release()
    t.join(2)
    assert g.stats() == (0, 0.0)


def test_unlimited_gate_never_queues():
    g = gateway.PriorityGate(0)
    g.acquire("kb")
    assert g.stats() == (0, 0.0)


# ---- 系统管理员的网关排队卡 ----


def _sys_admin() -> User:
    name, *_ = create_user(("sys_admin",))
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        db.expunge(u)
        return u


def _cards(user: User) -> list[mt.Task]:
    with SessionLocal() as db:
        return [t for t in mt.collect(db, user) if t.kind == "gateway_queue"]


def test_queue_card_only_when_over_threshold(monkeypatch):
    u = _sys_admin()
    monkeypatch.setattr(gateway, "queue_state", lambda: (0, 0.0))
    assert _cards(u) == []                                     # 恢复正常：卡自动消失
    monkeypatch.setattr(gateway, "queue_state", lambda: (25, 3.0))
    [c] = _cards(u)
    assert "25" in c.title and c.group == "exception" and c.layer_on(__import__("datetime").date.today()) == "today"
    monkeypatch.setattr(gateway, "queue_state", lambda: (2, 400.0))   # 人数不多但等太久，也出卡
    [c] = _cards(u)
    assert "分钟" in c.situation or "秒" in c.situation


def test_queue_card_not_for_business_roles(monkeypatch):
    monkeypatch.setattr(gateway, "queue_state", lambda: (99, 999.0))
    name, *_ = create_user(("project_lead",))
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        assert not [t for t in mt.collect(db, u) if t.kind == "gateway_queue"]


def test_sys_admin_can_list_my_tasks_but_not_return_or_trade(monkeypatch):
    monkeypatch.setattr(gateway, "queue_state", lambda: (30, 10.0))
    c = logged_in_client(app, create_user(("sys_admin",)))
    try:
        r = c.get("/api/my-tasks")
        assert r.status_code == 200, r.text
        assert [t["kind"] for t in r.json()["tasks"]] == ["gateway_queue"]
        assert c.post("/api/my-tasks/return", json={"kind": "confirmation", "ref_id": 1, "reason": "x"}).status_code == 403
        assert c.get("/api/my-tasks/group").status_code == 403
    finally:
        c.__exit__(None, None, None)


# ---- 投料箱“推荐为黄金样例”勾选 ----


@pytest.fixture()
def consultant(monkeypatch):
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda *a, **k: None)
    monkeypatch.setattr(jobs, "enqueue", lambda *a, **k: 1)
    c = logged_in_client(app, create_user(("consultant",)))
    yield c
    c.__exit__(None, None, None)


def test_golden_hint_stored_and_returned(consultant):
    r = consultant.post("/api/kb/intake", files={"file": ("黄金样例推荐 922.md", SOC_MD.replace("值班", "值班922-1").encode(),
                                                         "text/markdown")}, data={"golden": "true"})
    assert r.status_code == 201, r.text
    assert r.json()["golden_hint"] is True
    with SessionLocal() as db:
        assert db.get(KbUpload, r.json()["id"]).golden_hint is True
    r2 = consultant.post("/api/kb/intake", files={"file": ("普通投料 922.md", SOC_MD.replace("值班", "值班922-2").encode(),
                                                          "text/markdown")})
    assert r2.status_code == 201 and r2.json()["golden_hint"] is False


# ---- #968（54-v4 P20）：排队卡进“平台管理 · 运行状况”，运行状况页带排队数 ----


def test_queue_card_links_to_platform_admin_run_tab(monkeypatch):
    u = _sys_admin()
    monkeypatch.setattr(gateway, "queue_state", lambda: (25, 3.0))
    [c] = _cards(u)
    assert c.link == "/kb/card/setting"   # #1234 K2 ②：卡内改设置


def test_admin_models_reports_queue(monkeypatch):
    monkeypatch.setattr(gateway, "queue_state", lambda: (7, 65.0))
    c = logged_in_client(app, create_user(("sys_admin",)))
    try:
        q = c.get("/api/admin/models").json()["queue"]
    finally:
        c.__exit__(None, None, None)
    s = get_settings()
    assert q == {"waiting": 7, "oldest_seconds": 65.0, "alert": s.llm_queue_alert, "alert_seconds": s.llm_queue_alert_seconds}
