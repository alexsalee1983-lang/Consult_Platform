"""#2142：日常道的模型类任务（含 kb.sample_agent）限时，卡住即判失败、释放槽位、写审计；
jobs-cancel 只改任务状态并审计；jobs-stuck 给看门狗报 running 超过阈值的任务。"""
import json
import time
from datetime import timedelta

from sqlalchemy import select

from app import cli
from app.core.config import get_settings
from app.core.db import SessionLocal, utcnow
from app.kb import agent_sample
from app.models import AuditLog, Job
from app.services import jobs

MODEL = "test.model_2142"
PLAIN = "test.plain_2142"
K = [MODEL, PLAIN]


@jobs.handler(MODEL, model=True)
def _model(payload, ctx):
    if payload.get("hang"):
        while True:                      # 模拟卡在模型调用里：只能被限时结束
            time.sleep(0.01)


@jobs.handler(PLAIN)
def _plain(payload, ctx):
    if payload.get("hang"):
        while True:
            time.sleep(0.01)


def _clear():
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.kind.in_(K))):
            db.delete(j)
        db.commit()


def _enq(kind, payload=None, **kw):
    with SessionLocal() as db:
        return jobs.enqueue(db, kind, payload, created_by="tester", **kw)


def _get(jid) -> Job:
    with SessionLocal() as db:
        return db.get(Job, jid)


def _last_audit(action):
    with SessionLocal() as db:
        return db.scalar(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id.desc()))


def test_sample_agent_and_model_kinds_are_timed_on_short_lane():
    timed = jobs.timed_kinds()
    assert agent_sample.JOB in timed and MODEL in timed
    assert PLAIN not in timed
    assert not (timed & jobs.long_kinds())            # 长任务道仍按长任务时限
    assert get_settings().job_short_timeout_seconds > 0


def test_hung_model_job_on_short_lane_fails_and_frees_slot(monkeypatch):
    _clear()
    monkeypatch.setattr(get_settings(), "job_short_timeout_seconds", 1)
    hung = _enq(MODEL, {"hang": True}, max_attempts=3)
    t0 = time.monotonic()
    with SessionLocal() as db:
        assert jobs.run_once(db, "w", kinds=K, lane=jobs.LANE_SHORT) == jobs.FAILED
    assert time.monotonic() - t0 < 15
    j = _get(hung)
    assert j.status == jobs.FAILED and j.locked_until is None and j.attempts == 1   # 超时不重试
    assert j.last_error.startswith("JobTimeout") and "1 秒" in j.last_error
    d = json.loads(_last_audit("job.failed").detail)
    assert d["job_id"] == hung and d["error"].startswith("JobTimeout")
    nxt = _enq(MODEL)                                  # 槽位已释放：下一条照常执行
    with SessionLocal() as db:
        assert jobs.run_once(db, "w", kinds=K, lane=jobs.LANE_SHORT) == jobs.DONE
    assert _get(nxt).status == jobs.DONE
    _clear()


def test_timeout_kinds_configurable(monkeypatch):
    monkeypatch.setattr(get_settings(), "job_short_timeout_kinds", PLAIN)
    assert PLAIN in jobs.timed_kinds()
    monkeypatch.setattr(get_settings(), "job_short_timeout_seconds", 0)   # 0 = 关闭日常道限时
    assert jobs.timed_kinds() == set()


def test_cancel_only_changes_status_and_audits():
    _clear()
    q, r, done = _enq(PLAIN), _enq(PLAIN), _enq(PLAIN)
    with SessionLocal() as db:
        db.get(Job, r).status = jobs.RUNNING
        db.get(Job, done).status = jobs.DONE
        db.commit()
        assert jobs.cancel(db, q, actor="cli").status == jobs.FAILED
        assert jobs.cancel(db, r, actor="cli").status == jobs.FAILED
        assert jobs.cancel(db, done, actor="cli") is None          # 已结束的不动
        assert jobs.cancel(db, 99_999_999, actor="cli") is None
    for jid in (q, r):
        j = _get(jid)
        assert j.last_error.startswith("Cancelled") and j.locked_until is None and j.finished_at is not None
    assert _get(done).status == jobs.DONE
    d = json.loads(_last_audit("job.cancel").detail)
    assert d["job_id"] == r and d["kind"] == PLAIN and d["was"] == jobs.RUNNING
    _clear()


def test_cancelled_running_job_not_overwritten_when_handler_returns():
    """卡住的 worker 线程事后跑完，不把已取消的任务改回 done。"""
    _clear()
    jid = _enq(PLAIN)
    with SessionLocal() as db:
        job = jobs.claim(db, "w", kinds=K)
        with SessionLocal() as other:
            jobs.cancel(other, jid, actor="cli")
        assert jobs.run(db, job) == jobs.FAILED
    assert _get(jid).last_error.startswith("Cancelled")
    _clear()


def test_cli_jobs_cancel(capsys):
    _clear()
    jid = _enq(PLAIN)
    assert cli.main(["jobs-cancel", str(jid)]) == 0
    assert f"#{jid}" in capsys.readouterr().out and _get(jid).status == jobs.FAILED
    assert cli.main(["jobs-cancel", str(jid)]) == 1                 # 已结束：不改，退出码 1
    _clear()


def test_stuck_running_jobs_reported_for_watchdog(capsys):
    _clear()
    old, fresh = _enq(PLAIN), _enq(PLAIN)
    with SessionLocal() as db:
        for jid, ago in ((old, 90), (fresh, 5)):
            j = db.get(Job, jid)
            j.status, j.started_at = jobs.RUNNING, utcnow() - timedelta(minutes=ago)
        db.commit()
        ids = [j.id for j in jobs.stuck(db, minutes=60)]
    assert old in ids and fresh not in ids
    assert cli.main(["jobs-stuck", "--minutes", "60"]) == 1
    out = capsys.readouterr().out
    assert "告警" in out and f"#{old}" in out and f"#{fresh}" not in out
    _clear()
    assert cli.main(["jobs-stuck", "--minutes", "60"]) in (0, 1)    # 别的用例留下的任务不判
