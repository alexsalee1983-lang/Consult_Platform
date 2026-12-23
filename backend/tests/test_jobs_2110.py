"""#2110：重复排队清理、租期过期且用满重试的 running 任务回收判失败、批量道分流、评测门续租不缩短租期。"""
import json
from datetime import timedelta

from sqlalchemy import select

from app import cli
from app.core.config import get_settings
from app.core.db import SessionLocal, aware, utcnow
from app.models import AuditLog, Job
from app.services import eval_gate, jobs

BULK = "test.bulk_2110"
OTHER = "test.other_2110"
K = [BULK, OTHER]


@jobs.handler(BULK)
def _bulk(payload, ctx):
    pass


@jobs.handler(OTHER)
def _other(payload, ctx):
    pass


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


def test_dedup_keeps_one_queued_per_key_and_audits():
    _clear()
    a1, a2, b1 = _enq(BULK, {"version_id": 1}), _enq(BULK, {"version_id": 1}), _enq(BULK, {"version_id": 2})
    r1, r2 = _enq(BULK, {"version_id": 3}), _enq(BULK, {"version_id": 3})
    o1, o2 = _enq(OTHER, {"version_id": 1}), _enq(OTHER, {"version_id": 1})
    with SessionLocal() as db:
        db.get(Job, r1).status = jobs.RUNNING        # 已在执行的同版本：排队的那条也取消
        db.commit()
        assert jobs.active_values(db, BULK, "version_id") == {1, 2, 3}
        assert jobs.dedup_queued(db, BULK, "version_id", actor="cli", dry_run=True) == {"kept": 2, "cancelled": 2}
        assert _get(a2).status == jobs.QUEUED                       # dry-run 不改
        assert jobs.dedup_queued(db, BULK, "version_id", actor="cli") == {"kept": 2, "cancelled": 2}
        log = db.scalar(select(AuditLog).where(AuditLog.action == "job.dedup").order_by(AuditLog.id.desc()))
        assert json.loads(log.detail)["cancelled"] == 2
    assert [_get(i).status for i in (a1, a2, b1, r1, r2)] == ["queued", "failed", "queued", "running", "failed"]
    assert _get(a2).last_error.startswith("Cancelled")
    assert [_get(i).status for i in (o1, o2)] == ["queued", "queued"]   # 别的种类不动
    _clear()


def test_cli_jobs_dedup(capsys):
    _clear()
    _enq(BULK, {"version_id": 9})
    _enq(BULK, {"version_id": 9})
    assert cli.main(["jobs-dedup", "--kind", BULK, "--key", "version_id"]) == 0
    assert "已取消重复 1 条" in capsys.readouterr().out
    _clear()


def test_expired_running_job_with_attempts_used_up_is_failed_not_reclaimed():
    """租期已过（worker 中断或卡住）的 running 任务：用满重试的判失败并审计，没用满的照旧重领。"""
    _clear()
    stuck, retry = _enq(BULK, max_attempts=1), _enq(BULK, max_attempts=2)
    with SessionLocal() as db:
        for jid in (stuck, retry):
            j = db.get(Job, jid)
            j.status, j.attempts, j.locked_until = jobs.RUNNING, 1, utcnow() - timedelta(seconds=5)
        db.commit()
        got = jobs.claim(db, "w", kinds=[BULK])
        assert got is not None and got.id == retry and got.attempts == 2
        log = db.scalar(select(AuditLog).where(AuditLog.action == "job.failed").order_by(AuditLog.id.desc()))
        assert json.loads(log.detail)["job_id"] == stuck and json.loads(log.detail)["error"] == "LeaseExpired"
    j = _get(stuck)
    assert j.status == jobs.FAILED and j.last_error.startswith("LeaseExpired")
    with SessionLocal() as db:
        assert jobs.claim(db, "w", kinds=[BULK]) is None             # 再领也不会领到卡住的那条
    _clear()


def test_bulk_lane_takes_bulk_kinds_short_lane_skips_them(monkeypatch):
    _clear()
    monkeypatch.setattr(get_settings(), "job_bulk_kinds", BULK)
    monkeypatch.setattr(get_settings(), "job_bulk_workers", 2)
    b, o = _enq(BULK), _enq(OTHER)
    with SessionLocal() as db:
        assert jobs.bulk_workers() == 2
        got = jobs.claim(db, "w", lane=jobs.LANE_SHORT, kinds=K)
        assert got is not None and got.id == o
        assert jobs.claim(db, "w", lane=jobs.LANE_SHORT, kinds=K) is None
        got = jobs.claim(db, "w", lane=jobs.LANE_BULK, kinds=K)
        assert got is not None and got.id == b
    _clear()
    monkeypatch.setattr(get_settings(), "job_bulk_workers", 0)       # 不开批量道：仍走日常道
    b = _enq(BULK)
    with SessionLocal() as db:
        assert jobs.bulk_workers() == 0
        assert jobs.claim(db, "w", lane=jobs.LANE_BULK, kinds=K) is None
        got = jobs.claim(db, "w", lane=jobs.LANE_SHORT, kinds=K)
        assert got is not None and got.id == b
    _clear()


def test_default_bulk_kinds_include_evidence_fill():
    assert "kb.evidence_fill" in jobs.bulk_kinds() and jobs.bulk_workers() >= 1


def test_eval_gate_extend_lease_does_not_shorten_long_lease():
    _clear()
    jid = _enq(BULK)
    far = utcnow() + timedelta(seconds=7000)
    with SessionLocal() as db:
        j = db.get(Job, jid)
        j.status, j.locked_until = jobs.RUNNING, far
        db.commit()
    eval_gate._extend_lease(jid)
    assert aware(_get(jid).locked_until) >= far - timedelta(seconds=1)
    _clear()
