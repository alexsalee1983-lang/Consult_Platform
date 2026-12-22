"""#1927 后台任务分道 + 长任务超时：长任务占着长任务道时短任务照常领取完成；长任务超时即失败、释放槽位。"""
import threading
import time

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import AuditLog, Job
from app.services import jobs

LONG = "test.lane_long"
SHORT = "test.lane_short"
K = [LONG, SHORT]                       # 只看本文件的种类，别的用例留下的任务不干扰
GATE = threading.Event()
STARTED = threading.Event()


@jobs.handler(LONG)
def _long(payload, ctx):
    STARTED.set()
    if payload.get("hang"):
        while True:                      # 模拟卡死的长任务：只能被超时结束
            time.sleep(0.01)
    GATE.wait(10)


@jobs.handler(SHORT)
def _short(payload, ctx):
    pass


def _enqueue(kind, payload=None):
    with SessionLocal() as db:
        return jobs.enqueue(db, kind, payload, created_by="tester")


def _job(job_id) -> Job:
    with SessionLocal() as db:
        return db.get(Job, job_id)


def _long_kinds(monkeypatch, timeout=30):
    monkeypatch.setattr(get_settings(), "job_long_kinds", f"{LONG},eval_gate.run")
    monkeypatch.setattr(get_settings(), "job_long_timeout_seconds", timeout)


def test_default_long_kinds_from_config():
    kinds = jobs.long_kinds()
    assert {"eval_gate.run", "kb.batch_eval"} <= kinds
    assert "kb.ingest_run" not in kinds and "kb.agent_review" not in kinds


def test_short_lane_keeps_running_while_long_job_occupies_long_lane(monkeypatch):
    _long_kinds(monkeypatch)
    GATE.clear()
    STARTED.clear()
    long_id = _enqueue(LONG)
    short_id = _enqueue(SHORT)                       # 后入队，按先进先出本应排在长任务后面
    result: list[str | None] = []

    def long_lane():
        with SessionLocal() as db:
            result.append(jobs.run_once(db, "w-long", kinds=K, lane=jobs.LANE_LONG))

    t = threading.Thread(target=long_lane)
    t.start()
    assert STARTED.wait(5)
    with SessionLocal() as db:
        assert jobs.run_once(db, "w-short", kinds=K, lane=jobs.LANE_SHORT) == jobs.DONE   # 短任务不被长任务挡住
    with SessionLocal() as db:
        assert jobs.run_once(db, "w-long2", kinds=K, lane=jobs.LANE_LONG) is None        # 同一任务不重复领
        assert jobs.run_once(db, "w-short", kinds=K, lane=jobs.LANE_SHORT) is None       # 短任务道不领长任务
    assert _job(short_id).status == jobs.DONE
    assert _job(long_id).status == jobs.RUNNING
    GATE.set()
    t.join(10)
    assert result == [jobs.DONE] and _job(long_id).status == jobs.DONE


def test_long_lane_lease_covers_timeout(monkeypatch):
    _long_kinds(monkeypatch, timeout=7200)
    job_id = _enqueue(LONG)
    with SessionLocal() as db:
        job = jobs.claim(db, "w-long", kinds=K, lane=jobs.LANE_LONG)
        assert job is not None and job.id == job_id
        lease = (job.locked_until - job.started_at).total_seconds()
    assert lease > 7200                              # 运行中不会被别的 worker 当作租期过期重领
    with SessionLocal() as db:
        jobs.run(db, db.get(Job, job_id))


def test_long_job_timeout_fails_and_frees_slot(monkeypatch):
    _long_kinds(monkeypatch, timeout=1)
    STARTED.clear()
    long_id = _enqueue(LONG, {"hang": True})
    t0 = time.monotonic()
    with SessionLocal() as db:
        assert jobs.run_once(db, "w-long", kinds=K, lane=jobs.LANE_LONG) == jobs.FAILED
    assert time.monotonic() - t0 < 15
    job = _job(long_id)
    assert job.status == jobs.FAILED and job.locked_until is None
    assert job.last_error.startswith("JobTimeout") and "1 秒" in job.last_error
    assert job.attempts == 1                          # 超时不重试、不续租
    with SessionLocal() as db:
        audit = db.query(AuditLog).filter(AuditLog.action == "job.failed").order_by(AuditLog.id.desc()).first()
        assert audit is not None and "JobTimeout" in (audit.detail or "")
    nxt = _enqueue(LONG)                              # 槽位已释放：下一条长任务照常领取
    GATE.set()
    with SessionLocal() as db:
        assert jobs.run_once(db, "w-long", kinds=K, lane=jobs.LANE_LONG) == jobs.DONE
    assert _job(nxt).status == jobs.DONE


def test_worker_short_lane_loop_skips_long_jobs(monkeypatch):
    from app import worker

    _long_kinds(monkeypatch)
    long_id = _enqueue(LONG)
    short_id = _enqueue(SHORT)
    rounds = {"n": 0}

    def stop():
        rounds["n"] += 1
        return _job(short_id).status == jobs.DONE or rounds["n"] > 200

    worker.lane_loop(jobs.LANE_SHORT, "w-main", stop, idle=lambda: None)
    assert _job(short_id).status == jobs.DONE
    assert _job(long_id).status == jobs.QUEUED       # 长任务留给长任务道
    with SessionLocal() as db:                         # 收尾：不留给别的用例
        db.get(Job, long_id).status = jobs.DONE
        db.commit()
