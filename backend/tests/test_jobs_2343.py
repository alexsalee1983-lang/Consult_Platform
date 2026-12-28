"""#2343：模型一直不回 → 限时到 → 下一个任务仍被领走并做完；超时线程不占网关并发位，僵死线程可计数、超限 worker 自退出。

#1722 环境 K：处理器里 `except Exception` 吞掉注入的 JobTimeout 后继续跑，孤立线程一直占着网关并发位
（LLM_MAX_CONCURRENCY），几次超时后知识道的模型调用全排在网关里，kb_reviews 零新增，只能人工重启。
"""
import threading
import time

import httpx
import pytest
from sqlalchemy import select

from app import worker
from app.core import metrics
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import Job
from app.services import gateway, jobs

SWALLOW = "test.swallow_2343"
GATED = "test.gated_2343"
K = [SWALLOW, GATED]


@jobs.handler(SWALLOW, model=True)
def _swallow(payload, ctx):
    """占着网关并发位、模型一直不回；常见写法 except Exception 重试会把注入的超时吞掉。"""
    with gateway._slot("kb"):
        while True:
            try:
                time.sleep(0.01)
            except Exception:  # noqa: BLE001  模拟处理器里的宽 except
                continue


@jobs.handler(GATED, model=True)
def _gated(payload, ctx):
    with gateway._slot("kb"):
        pass


def _clear():
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.kind.in_(K))):
            db.delete(j)
        db.commit()


def _enq(kind, payload=None, **kw):
    with SessionLocal() as db:
        return jobs.enqueue(db, kind, payload, created_by="tester", **kw)


def _wait_orphans_gone(limit=10.0):
    end = time.monotonic() + limit
    while jobs.orphan_count() and time.monotonic() < end:
        time.sleep(0.05)
    return jobs.orphan_count()


@pytest.fixture
def gate1(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_max_concurrency", 1)
    monkeypatch.setattr(get_settings(), "job_short_timeout_seconds", 1)
    monkeypatch.setattr(jobs, "TIMEOUT_GRACE", 0.5)
    gateway._gate = None
    _clear()
    yield
    _wait_orphans_gone()
    gateway._gate = None
    _clear()


def test_timeout_not_swallowed_and_next_job_still_runs(gate1):
    hung = _enq(SWALLOW)
    with SessionLocal() as db:
        assert jobs.run_once(db, "w", kinds=K, lane=jobs.LANE_SHORT) == jobs.FAILED
    with SessionLocal() as db:
        assert db.get(Job, hung).last_error.startswith("JobTimeout")
    nxt = _enq(GATED)                       # 并发位已由超时线程交回：下一条拿到位、做完
    with SessionLocal() as db:
        assert jobs.run_once(db, "w", kinds=K, lane=jobs.LANE_SHORT) == jobs.DONE
        assert db.get(Job, nxt).status == jobs.DONE
    assert _wait_orphans_gone() == 0


def test_gate_waiter_interrupted_does_not_block_later_callers(monkeypatch):
    """排队等并发位时被注入超时的等待者要出队，否则同级后来者永远轮不到（min(_waiting) 一直是它）。"""
    g = gateway.PriorityGate(1)
    g.acquire("kb")                                         # 位被占
    err: list[BaseException] = []

    def waiter():
        try:
            g.acquire("kb")
        except jobs.JobTimeout as e:
            err.append(e)

    t = threading.Thread(target=waiter, daemon=True)
    t.start()
    time.sleep(0.1)
    import ctypes
    ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(t.ident), ctypes.py_object(jobs.JobTimeout))
    with g._cv:
        g._cv.notify_all()                                  # 唤醒后异常在 wait 里抛出
    t.join(2)
    assert err and not t.is_alive()
    assert g.stats() == (0, 0.0)                            # 已出队
    g.release()
    done = threading.Event()
    threading.Thread(target=lambda: (g.acquire("kb"), done.set()), daemon=True).start()
    assert done.wait(2), "后来的同级调用者应拿到并发位"


def test_orphan_counted_in_gauge_and_worker_exits_when_full(monkeypatch):
    """僵死线程（超时后仍不结束）计数进 cp_jobs_orphan_threads；达到 JOB_ORPHAN_MAX 时 worker 停止领取、自退出由 compose 拉起。"""
    release = threading.Event()
    t = threading.Thread(target=release.wait, daemon=True)  # 卡在 C 层等待，注入的异常进不去
    t.start()
    jobs._track_orphan(t)
    try:
        assert jobs.orphan_count() == 1
        assert metrics.JOB_ORPHANS._value.get() == 1
        monkeypatch.setattr(get_settings(), "job_orphan_max", 1)
        monkeypatch.setattr(worker, "_stop", False)
        assert worker._check_orphans() is True and worker._stop is True
        monkeypatch.setattr(worker, "_stop", False)
        monkeypatch.setattr(get_settings(), "job_orphan_max", 0)   # 0 = 不自退
        assert worker._check_orphans() is False and worker._stop is False
    finally:
        release.set()
        t.join(2)
    assert jobs.orphan_count() == 0 and metrics.JOB_ORPHANS._value.get() == 0


def test_gateway_total_deadline_caps_retries(monkeypatch):
    """#2343-3：每次请求 300 秒墙钟 × 重试 3 次会叠到 900 秒；整体截止 LLM_TOTAL_DEADLINE_SECONDS 到点不再重试。"""
    s = get_settings()
    monkeypatch.setattr(s, "llm_call_deadline_seconds", 0.4)
    monkeypatch.setattr(s, "llm_total_deadline_seconds", 0.6)
    monkeypatch.setattr(s, "llm_max_retries", 5)
    monkeypatch.setattr(s, "llm_retry_backoff_seconds", 0.01)
    calls = []

    def handler(request):
        calls.append(1)
        time.sleep(1.0)
        return httpx.Response(200, json={})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    t0 = time.monotonic()
    with gateway._deadline_scope(), pytest.raises(gateway.GatewayError) as ei:
        gateway._send_with_retry(client, {}, False, "http://llm.invalid/v1/chat/completions", {})
    assert time.monotonic() - t0 < 1.5
    assert ei.value.timeout and len(calls) <= 2
