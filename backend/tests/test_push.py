"""六期 A198（#1442）：通知中心与未读数、单一 SSE 推送通道。
- 通知 = 推送给本人的待办卡（与左栏角标同口径：默认“今天必须”，选“每张卡都推送”时全推）；已读按卡记在 Redis（测试用内存）。
- 推送：每个进程一个变更快照轮询（读表版本号、任务、待办表），有变化才发 changed；未读数变了才发 unread。多进程下以库为准。"""
import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app.core import sessions
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.project import my_tasks as mt
from app.project import notifications as nt
from app.project import task_store
from app.services import jobs, push

from .conftest import create_user, logged_in_client


def _task(kind: str, ref_id: int, layer: str = "today", blocked: str = "") -> mt.Task:
    return mt.Task(kind=kind, ref_id=ref_id, title=f"卡 {ref_id}", link=f"/x/{ref_id}", project_code="BANK-A",
                   layer=layer, blocked=blocked)


@pytest.fixture()
def fake_tasks(monkeypatch):
    box: list[mt.Task] = []
    monkeypatch.setattr(mt, "summary", lambda db, user: {"tasks": list(box)})
    return box


@pytest.fixture()
def consultant():
    c = logged_in_client(app, create_user(roles=("consultant",)))
    yield c
    c.__exit__(None, None, None)


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_notifications_list_pushed_cards_and_unread(consultant, fake_tasks):
    fake_tasks += [_task("confirmation", 1), _task("confirmation", 2, layer="week"), _task("sign", 3, blocked="等别人")]
    r = consultant.get("/api/notifications")
    assert r.status_code == 200, r.text
    d = r.json()
    assert [i["key"] for i in d["items"]] == ["confirmation:1"]          # 默认只推“今天必须”，别人卡住的不推
    assert d["unread"] == 1 and d["items"][0]["read"] is False
    assert d["items"][0]["link"] == "/x/1" and d["items"][0]["project_code"] == "BANK-A"


def test_mark_read_then_new_card_is_unread(consultant, fake_tasks):
    fake_tasks.append(_task("confirmation", 1))
    r = consultant.post("/api/notifications/read", json={})
    assert r.status_code == 200 and r.json()["unread"] == 0
    fake_tasks.append(_task("confirmation", 5))
    d = consultant.get("/api/notifications").json()
    assert d["unread"] == 1
    assert {i["key"]: i["read"] for i in d["items"]} == {"confirmation:1": True, "confirmation:5": False}
    # 只标一张
    assert consultant.post("/api/notifications/read", json={"keys": ["confirmation:5"]}).json()["unread"] == 0


def test_notify_mode_all_pushes_every_open_card(consultant, fake_tasks):
    fake_tasks += [_task("confirmation", 1), _task("confirmation", 2, layer="wait")]
    assert consultant.put("/api/auth/prefs", json={"notify_mode": "all"}).status_code == 200
    assert consultant.get("/api/notifications").json()["unread"] == 2


def test_seen_set_is_capped(fake_tasks):
    fake_tasks += [_task("confirmation", i) for i in range(nt.SEEN_CAP + 50)]
    nt.mark_read(99999, [f"confirmation:{i}" for i in range(nt.SEEN_CAP + 50)])
    assert len(nt.seen(99999)) == nt.SEEN_CAP


def test_snapshot_reports_changed_tables_and_jobs():
    with SessionLocal() as db:
        before = push.snapshot(db)
    task_store.bump(["projects"])
    with SessionLocal() as db:
        jobs.enqueue(db, "system.selfcheck", {}, created_by="t")
        mid = push.snapshot(db)
    changed = push.diff(before, mid)
    assert "projects" in changed and "jobs" in changed
    with SessionLocal() as db:                                   # 待办表刷新任务本身不算“任务有变化”，免得自己触发自己
        jobs.enqueue(db, task_store.REFRESH_JOB, {}, created_by="system")
        after = push.snapshot(db)
    assert "jobs" not in push.diff(mid, after)
    assert push.diff(after, after) == set()


def test_diff_hides_internal_names():
    assert push.diff({"ext:audit:x": 1, "projects": 1}, {"ext:audit:x": 2, "projects": 1}) == set()


def _events(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line and not line.startswith(":"))
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


def test_events_stream_sends_unread_then_ends(consultant, fake_tasks, monkeypatch):
    fake_tasks.append(_task("confirmation", 1))
    monkeypatch.setattr(get_settings(), "push_stream_seconds", 0.3)
    monkeypatch.setattr(get_settings(), "push_poll_seconds", 0.05)
    r = consultant.get("/api/events")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["x-accel-buffering"] == "no"
    assert "retry: " in r.text
    ev = _events(r.text)
    assert ev[0][0] == "unread" and ev[0][1]["unread"] == 1
    assert isinstance(ev[0][1]["quiet"], bool)                     # #1822：勿扰随未读数一起推


def test_events_requires_login(client):
    assert client.get("/api/events").status_code == 401


def test_hub_fans_out_changes_to_every_connection(monkeypatch):
    monkeypatch.setattr(get_settings(), "push_poll_seconds", 0.02)

    async def main() -> tuple[set[str], set[str]]:
        h = push.Hub()
        a, b = h.subscribe(), h.subscribe()
        await asyncio.sleep(0.2)                                   # 先取到基准快照
        await asyncio.to_thread(task_store.bump, ["deliverables"])  # 别的进程或 worker 提交了改动：库里版本号变了
        got = await asyncio.wait_for(a.get(), 3), await asyncio.wait_for(b.get(), 3)
        h.unsubscribe(a)
        h.unsubscribe(b)
        await asyncio.wait_for(h.task, 3)                          # 没有连接了，轮询器自己停
        return got

    got_a, got_b = asyncio.run(main())
    assert "deliverables" in got_a and got_a == got_b


def test_events_does_not_extend_session(consultant, fake_tasks, monkeypatch):
    monkeypatch.setattr(get_settings(), "push_stream_seconds", 0.1)
    store = sessions.get_store()
    calls: list[str] = []
    monkeypatch.setattr(store, "touch", lambda k, ttl: calls.append(k))
    assert consultant.get("/api/events").status_code == 200
    assert calls == []                                             # 开着的页面不能让会话永不超时
    consultant.get("/api/notifications")
    assert calls                                                   # 普通接口照常续期
