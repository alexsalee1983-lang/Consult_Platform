"""#2142：日常道的模型类任务（含 kb.sample_agent）限时，卡住即判失败、释放槽位、写审计；
jobs-cancel 只改任务状态并审计；jobs-stuck 给看门狗报 running 超过阈值的任务。"""
import json
import time
from datetime import timedelta

from sqlalchemy import select

from app import cli
from app.core.config import get_settings
from app.core.db import SessionLocal, aware, utcnow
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


def test_every_non_long_kind_timed_by_default():
    """统筹审阅 1、3：日常道、补全道、批量道所有种类都有默认限时（默认 900 秒），31803 的 kb.source_fill_backfill 也管得到。"""
    assert get_settings().job_short_timeout_seconds == 900
    for kind in (MODEL, PLAIN, "kb.source_fill", "kb.evidence_fill"):
        assert jobs.job_timeout(kind) == 900, kind
    for kind in (agent_sample.JOB, "kb.source_fill_backfill"):   # 内置单独时限，仍有上限
        assert 900 < jobs.job_timeout(kind) <= 3600, kind
    for kind in jobs.long_kinds():                       # 长任务道仍按长任务时限
        assert jobs.job_timeout(kind) == jobs.long_timeout()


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


def test_hung_plain_job_also_timed(monkeypatch):
    """不是 model 类的任务（如 kb.source_fill_backfill）卡住同样到时判失败。"""
    _clear()
    monkeypatch.setattr(get_settings(), "job_short_timeout_seconds", 1)
    hung = _enq(PLAIN, {"hang": True})
    with SessionLocal() as db:
        assert jobs.run_once(db, "w", kinds=K, lane=jobs.LANE_SHORT) == jobs.FAILED
    assert _get(hung).last_error.startswith("JobTimeout")
    _clear()


def test_timeout_overrides_and_off(monkeypatch):
    monkeypatch.setattr(get_settings(), "job_timeout_overrides", f"{PLAIN}=120, {MODEL}=0")
    assert jobs.job_timeout(PLAIN) == 120
    assert jobs.job_timeout(MODEL) == 0                 # 单独设 0 = 该种类不限时
    assert jobs.job_timeout("test.unlisted_2142") == 900
    monkeypatch.setattr(get_settings(), "job_short_timeout_seconds", 0)   # 0 = 关闭默认限时，单独设的仍生效
    assert jobs.job_timeout("test.unlisted_2142") == 0 and jobs.job_timeout(PLAIN) == 120


def test_lease_covers_timeout_no_reap_or_double_claim(monkeypatch):
    """统筹审阅 2：限时种类的租期 = 限时 + LONG_LEASE_MARGIN；过了默认 300 秒租期、没到限时，不被 reap，也不被别的 worker 重领。"""
    _clear()
    jid = _enq(PLAIN, max_attempts=1)
    with SessionLocal() as db:
        job = jobs.claim(db, "w1", kinds=K, lane=jobs.LANE_SHORT)
        assert job.id == jid
        lease = (aware(job.locked_until) - aware(job.started_at)).total_seconds()
        assert lease >= jobs.job_timeout(PLAIN) + jobs.LONG_LEASE_MARGIN
    later = utcnow() + timedelta(seconds=jobs.DEFAULT_LEASE_SECONDS + 60)   # 处理器跑过了默认租期、没到限时
    monkeypatch.setattr(jobs, "utcnow", lambda: later)
    jid2 = _enq(PLAIN, max_attempts=3)
    with SessionLocal() as db:
        j2 = db.get(Job, jid2)
        j2.status, j2.attempts, j2.started_at = jobs.RUNNING, 1, utcnow()
        j2.locked_until = utcnow() + timedelta(seconds=jobs.job_timeout(PLAIN) + jobs.LONG_LEASE_MARGIN)
        db.commit()
        assert jobs.claim(db, "w2", kinds=K, lane=jobs.LANE_SHORT) is None          # 两条都不重领
    assert _get(jid).status == jobs.RUNNING and _get(jid2).status == jobs.RUNNING  # 也不判 LeaseExpired
    _clear()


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


def test_builtin_overrides_for_known_long_short_kinds(monkeypatch):
    """#2142 试用机实测（12-24，近 7 天 done 最长耗时）：kb.source_fill_backfill 2315 秒、kb.sample_agent 远超 900 秒，
    默认 900 秒会误杀正常任务；代码内置单独时限，.env 里 JOB_TIMEOUT_OVERRIDES 为空也生效，.env 设了的优先。"""
    monkeypatch.setattr(get_settings(), "job_timeout_overrides", "")
    assert jobs.job_timeout("kb.source_fill_backfill") == 3600
    assert jobs.job_timeout(agent_sample.JOB) == 3600
    assert jobs.job_timeout(PLAIN) == 900
    monkeypatch.setattr(get_settings(), "job_timeout_overrides", "kb.source_fill_backfill=7200")
    assert jobs.job_timeout("kb.source_fill_backfill") == 7200


def test_sample_agent_takes_bulk_lane_not_short_lane(monkeypatch):
    """#2142 第 1 条：kb.sample_agent 单条可跑满 3600 秒，不再占日常道唯一槽位（饿死 kb.source_fill_backfill），
    改走批量道（并发上限 = JOB_BULK_WORKERS）；.env 里 JOB_BULK_KINDS 只写 kb.evidence_fill 也生效，JOB_BULK_WORKERS=0 时回日常道。"""
    monkeypatch.setattr(get_settings(), "job_bulk_kinds", "kb.evidence_fill")
    monkeypatch.setattr(get_settings(), "job_bulk_workers", 3)
    assert agent_sample.JOB in jobs.bulk_kinds()
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.kind.in_([agent_sample.JOB, PLAIN]))):
            db.delete(j)
        db.commit()
        s = jobs.enqueue(db, agent_sample.JOB, {}, created_by="tester")
        p = jobs.enqueue(db, PLAIN, {}, created_by="tester")
        kinds = [agent_sample.JOB, PLAIN]
        got = jobs.claim(db, "w", lane=jobs.LANE_SHORT, kinds=kinds)
        assert got is not None and got.id == p
        assert jobs.claim(db, "w", lane=jobs.LANE_SHORT, kinds=kinds) is None   # 日常道不领抽检
        got = jobs.claim(db, "w", lane=jobs.LANE_BULK, kinds=kinds)
        assert got is not None and got.id == s
        for j in db.scalars(select(Job).where(Job.kind.in_(kinds))):
            db.delete(j)
        db.commit()
    monkeypatch.setattr(get_settings(), "job_bulk_workers", 0)
    assert agent_sample.JOB not in jobs.bulk_kinds()


def test_ingest_run_and_gap_week_take_bulk_lane_feed_keeps_short_lane(monkeypatch):
    """#2560：kb.ingest_run、kb.gap_week 常跑过 900 秒，留在日常道会占死唯一槽位，投料（kb.parse → kb.deid → deid_pending）排不上；
    两者固定走批量道、时限 3600 秒，日常道先领投料任务。"""
    monkeypatch.setattr(get_settings(), "job_bulk_kinds", "kb.evidence_fill")
    monkeypatch.setattr(get_settings(), "job_bulk_workers", 3)
    monkeypatch.setattr(get_settings(), "job_timeout_overrides", "")
    slow = ["kb.ingest_run", "kb.gap_week"]
    feed = ["kb.parse", "kb.deid"]
    for k in slow:
        assert k in jobs.bulk_kinds()
        assert jobs.job_timeout(k) == 3600
    kinds = slow + feed
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.kind.in_(kinds))):
            db.delete(j)
        db.commit()
        slow_ids = {jobs.enqueue(db, k, {}, created_by="tester") for k in slow}   # 先排的慢任务
        feed_ids = {jobs.enqueue(db, k, {}, created_by="tester") for k in feed}
        got = {jobs.claim(db, "w", lane=jobs.LANE_SHORT, kinds=kinds).id for _ in feed}
        assert got == feed_ids
        assert jobs.claim(db, "w", lane=jobs.LANE_SHORT, kinds=kinds) is None       # 日常道不领入库与周汇总
        got = {jobs.claim(db, "w", lane=jobs.LANE_BULK, kinds=kinds).id for _ in slow}
        assert got == slow_ids
        for j in db.scalars(select(Job).where(Job.kind.in_(kinds))):
            db.delete(j)
        db.commit()
