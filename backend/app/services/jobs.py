"""后台任务队列：数据库存任务，Redis 只负责唤醒 worker。

- enqueue()：写一条 queued 任务并提交，再往 Redis 推一个唤醒信号（Redis 不可用时 worker 也会定时轮询，不丢任务）。
- claim()：worker 领取一条到期任务。PostgreSQL 上用 FOR UPDATE SKIP LOCKED，多个 worker 同时领取也不会重复；
  领取后设租期（locked_until），worker 崩溃时租期过后任务会被别的 worker 重新领取。
- 失败按指数退避重试（30 秒、1 分钟、2 分钟……最长 1 小时），超过 max_attempts 次标记 failed 并写审计。
- 处理器必须可重复执行（同一任务可能因超时被执行两次），用 @handler("种类") 注册。
- 总成附录 F.3：用模型的任务（@handler(..., model=True)）在网关判“模型不可用”时不算失败，按 1、2、4、8、16 分钟、
  之后每 30 分钟排队重试，最长 24 小时；超时转失败（last_error=OUTAGE_EXPIRED，发起人收例外卡“重新提交 / 改为手写”）；
  恢复后 release_waiting() 把等待中的一起放出，按入队先后执行。
- payload 只放编号、对象键等引用（最多 4KB），不放客户原文；last_error 只记错误类型和 JobError 的说明，不记异常原文。
"""
from __future__ import annotations

import functools
import inspect
import json
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from ..core import audit, metrics
from ..core.db import aware, utcnow
from ..models import Job

WAKE_KEY = "jobs:wake"
MAX_PAYLOAD = 4096
BACKOFF_BASE_SECONDS = 30
BACKOFF_MAX_SECONDS = 3600
DEFAULT_LEASE_SECONDS = 300

QUEUED, RUNNING, DONE, FAILED = "queued", "running", "done", "failed"
OUTAGE_WAIT = "等模型恢复"                       # last_error 标记：排队等模型恢复
OUTAGE_EXPIRED = "模型不可用超过 24 小时"         # last_error 标记：等满 24 小时转失败
OUTAGE_HANDWRITE = "已改为手写"                  # 发起人在例外卡上选了“改为手写”
OUTAGE_STEPS = (60, 120, 240, 480, 960)           # 秒：1、2、4、8、16 分钟
OUTAGE_EVERY = 1800                              # 之后每 30 分钟
OUTAGE_MAX = 24 * 3600
MODEL_KINDS: set[str] = set()                    # 用模型的任务种类（Agent 起草与重写、notes.anchor / points、import.match、提示栏、问答）

_handlers: dict[str, Callable[[dict, JobContext], None]] = {}
_claim_lock = threading.Lock()   # SQLite（单元测试）没有 SKIP LOCKED，进程内串行领取


class JobError(Exception):
    """处理器主动抛出的错误：message 必须是不含客户原文的说明，会写进 last_error。retry=False 表示不再重试。"""

    def __init__(self, message: str, retry: bool = True):
        super().__init__(message)
        self.retry = retry


@dataclass
class JobContext:
    job_id: int
    kind: str
    attempt: int
    project_code: str
    created_by: str


def handler(kind: str, *, with_db: bool = False, model: bool = False):
    """注册处理器。with_db=True（A196 CQ-06）：处理器写成 fn(db, payload, ctx)，由这里开关数据库会话；
    注册和返回的都是 fn(payload, ctx) 形状，worker 与测试照旧直接调用。提交仍由处理器自己决定，异常照旧交 run() 记失败并重试。"""
    def deco(fn):
        if kind in _handlers:
            raise ValueError(f"任务种类重复注册：{kind}")
        target = fn
        if with_db:
            @functools.wraps(fn)
            def target(payload: dict, ctx: JobContext | None) -> None:
                from ..core import db as core_db   # 调用时再取，测试替换 core.db.SessionLocal 照样生效

                with core_db.SessionLocal() as db:
                    fn(db, payload, ctx)
            del target.__wrapped__              # validate_handlers 按外层 (payload, ctx) 校验签名
        _handlers[kind] = target
        if model:
            MODEL_KINDS.add(kind)
        return target
    return deco


def registered() -> list[str]:
    return sorted(_handlers)


def validate_handlers() -> None:
    """启动时校验：每个处理器都能按 fn(payload, ctx) 调用（四期 G7，#307），不符合直接抛错拒绝启动。"""
    bad = []
    for kind, fn in sorted(_handlers.items()):
        try:
            if inspect.iscoroutinefunction(fn):
                raise TypeError("worker 同步调用处理器，不能是 async 函数")
            inspect.signature(fn).bind({}, None)
        except (TypeError, ValueError) as e:
            bad.append(f"{kind}：{e}")
    if bad:
        raise RuntimeError("后台任务处理器签名与调用约定 fn(payload, ctx) 不一致：" + "；".join(bad))


def _wake() -> None:
    try:
        import redis

        from ..core.config import get_settings

        redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=1, socket_timeout=1).lpush(WAKE_KEY, 1)
    except Exception:  # noqa: BLE001  唤醒失败不影响任务，worker 会定时轮询
        pass


def enqueue(db: Session, kind: str, payload: dict | None = None, *, created_by: str, project_code: str = "",
            max_attempts: int = 5, delay_seconds: int = 0) -> int:
    if kind not in _handlers:
        raise ValueError(f"未注册的任务种类：{kind}")
    text_payload = json.dumps(payload or {}, ensure_ascii=False, sort_keys=True)
    if len(text_payload.encode()) > MAX_PAYLOAD:
        raise ValueError("任务参数过大：只放编号、对象键等引用，不放文件内容或原文")
    job = Job(kind=kind, payload=text_payload, status=QUEUED, attempts=0, max_attempts=max_attempts,
              run_after=utcnow() + timedelta(seconds=delay_seconds), project_code=project_code,
              created_by=created_by[:64])
    db.add(job)
    db.commit()
    _wake()
    return job.id


def claim(db: Session, worker_id: str, lease_seconds: int = DEFAULT_LEASE_SECONDS,
          kinds: Sequence[str] | None = None) -> Job | None:
    """领取一条到期任务（含租期已过的 running 任务），返回时已提交为 running。kinds 限定只领这些种类。"""
    now = utcnow()
    due = or_(and_(Job.status == QUEUED, Job.run_after <= now),
              and_(Job.status == RUNNING, Job.locked_until < now))
    q = select(Job).where(due).order_by(Job.run_after, Job.id).limit(1)
    if kinds:
        q = q.where(Job.kind.in_(list(kinds)))
    postgres = db.get_bind().dialect.name == "postgresql"
    if postgres:
        q = q.with_for_update(skip_locked=True)
    with _claim_lock if not postgres else _nullctx():
        job = db.scalars(q).first()
        if job is None:
            db.rollback()
            return None
        job.status = RUNNING
        job.attempts += 1
        job.worker = worker_id[:64]
        job.started_at = now
        job.locked_until = now + timedelta(seconds=lease_seconds)
        db.commit()
    return job


class _nullctx:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def backoff_seconds(attempt: int) -> int:
    return min(BACKOFF_BASE_SECONDS * 2 ** max(attempt - 1, 0), BACKOFF_MAX_SECONDS)


def outage_delay(n: int) -> int:
    """第 n 次（从 1 起）等模型恢复的退避秒数。"""
    return OUTAGE_STEPS[n - 1] if 1 <= n <= len(OUTAGE_STEPS) else OUTAGE_EVERY


def outage_next(waited: float) -> int:
    """已等 waited 秒时，到下一次重试还要几秒：重试时刻落在 1、3、7、15、31 分钟，之后每 30 分钟（与入队时刻对齐，
    不依赖重试次数，worker 重启、重复领取都不打乱）。"""
    at = 0
    for n in range(1, 10_000):
        at += outage_delay(n)
        if at > waited:
            return max(int(at - waited), 1)
    return OUTAGE_EVERY  # pragma: no cover


def _model_down(e: Exception | None) -> bool:
    from . import gateway

    if e is None:                        # 领取前只看已有判定（连续超时、缓存的健康检查），不为每个任务打健康检查
        return gateway.unavailable(probe=False)
    if isinstance(e, gateway.ModelUnavailable) or (isinstance(e, gateway.GatewayError) and e.timeout):
        return True
    return isinstance(e, gateway.GatewayError) and gateway.unavailable()   # 连接失败等：健康检查也失败才算不可用


def _outage(db: Session, job: Job) -> str:
    """模型不可用：不消耗普通重试次数，排队等恢复；从入队起满 24 小时转失败。"""
    job.attempts = max(job.attempts - 1, 0)
    job.locked_until = None
    waited = (utcnow() - aware(job.created_at)).total_seconds()
    if waited >= OUTAGE_MAX:
        _finish(db, job, FAILED, OUTAGE_EXPIRED)
        audit.record(db, actor="worker", action="job.failed", result="error", project_code=job.project_code,
                     job_id=job.id, kind=job.kind, attempts=job.attempts, error=OUTAGE_EXPIRED)
        return FAILED
    job.status, job.last_error = QUEUED, OUTAGE_WAIT
    job.run_after = utcnow() + timedelta(seconds=outage_next(waited))
    db.commit()
    return QUEUED


def release_waiting(db: Session) -> int:
    """worker 每分钟调用：先做健康检查（结果有缓存，领取前的判定据此生效）；恢复后等模型恢复的任务全部立即到期，
    claim 按 (run_after, id) 领取即入队先后（先进先出）。返回放出的条数。"""
    from . import gateway

    if gateway.unavailable():
        return 0
    if not db.scalar(select(func.count()).select_from(Job).where(Job.status == QUEUED, Job.last_error == OUTAGE_WAIT)):
        return 0
    n = db.execute(update(Job).where(Job.status == QUEUED, Job.last_error == OUTAGE_WAIT)
                   .values(run_after=utcnow(), last_error="")).rowcount
    db.commit()
    if n:
        audit.record(db, actor="worker", action="job.model_recovered", result="allowed", count=n)
        _wake()
    return n


def outage_waiting(db: Session) -> bool:
    """库里有等模型恢复的任务（worker 判的不可用，Web 进程据此也显示）。"""
    return bool(db.scalar(select(Job.id).where(Job.status == QUEUED, Job.last_error == OUTAGE_WAIT).limit(1)))


def queued_for(db: Session, username: str) -> int:
    """本人发起、等模型恢复的任务数。"""
    return db.scalar(select(func.count()).select_from(Job).where(
        Job.status == QUEUED, Job.last_error == OUTAGE_WAIT, Job.created_by == username[:64])) or 0


OUTAGE_RESUBMITTED = "已重新提交"


def expired_for(db: Session, username: str) -> list[Job]:
    """本人发起、等满 24 小时转失败、还没处理（重新提交 / 改为手写）的任务：发起人的例外卡。"""
    return list(db.scalars(select(Job).where(Job.status == FAILED, Job.last_error == OUTAGE_EXPIRED,
                                             Job.created_by == username[:64]).order_by(Job.id)))


def resolve_expired(db: Session, job_id: int, username: str, resubmit: bool) -> Job | None:
    """发起人处理例外卡：resubmit=True 按原参数重新入队（新的 24 小时），否则标“改为手写”。不是本人的、不是这类卡返回 None。"""
    job = db.get(Job, job_id)
    if job is None or job.status != FAILED or job.last_error != OUTAGE_EXPIRED or job.created_by != username[:64]:
        return None
    job.last_error = OUTAGE_RESUBMITTED if resubmit else OUTAGE_HANDWRITE
    db.commit()
    if resubmit:
        new_id = enqueue(db, job.kind, json.loads(job.payload or "{}"), created_by=job.created_by,
                         project_code=job.project_code, max_attempts=job.max_attempts)
        return db.get(Job, new_id)
    return job


def _finish(db: Session, job: Job, status: str, error: str = "") -> None:
    job.status = status
    job.locked_until = None
    job.finished_at = utcnow()
    job.last_error = error[:200]
    db.commit()


def run(db: Session, job: Job) -> str:
    """执行一条已领取的任务，返回最终状态（done / queued 等待重试 / failed）。"""
    kind, start = job.kind, time.perf_counter()
    status = _run(db, job)
    metrics.JOBS.labels(kind, status).inc()
    metrics.JOB_LATENCY.labels(kind).observe(time.perf_counter() - start)
    return status


def _run(db: Session, job: Job) -> str:
    fn = _handlers.get(job.kind)
    ctx = JobContext(job_id=job.id, kind=job.kind, attempt=job.attempts, project_code=job.project_code,
                     created_by=job.created_by)
    model = job.kind in MODEL_KINDS
    if model and _model_down(None):
        return _outage(db, job)
    try:
        if fn is None:
            raise JobError(f"没有处理器：{job.kind}", retry=False)
        fn(json.loads(job.payload or "{}"), ctx)
    except Exception as e:  # noqa: BLE001
        db.rollback()
        if model and _model_down(e):
            return _outage(db, job)
        retry = getattr(e, "retry", True)
        error = f"{type(e).__name__}: {e}" if isinstance(e, JobError) else type(e).__name__
        if retry and job.attempts < job.max_attempts:
            job.status = QUEUED
            job.locked_until = None
            job.last_error = error[:200]
            job.run_after = utcnow() + timedelta(seconds=backoff_seconds(job.attempts))
            db.commit()
            return QUEUED
        _finish(db, job, FAILED, error)
        audit.record(db, actor="worker", action="job.failed", result="error", project_code=job.project_code,
                     job_id=job.id, kind=job.kind, attempts=job.attempts, error=error[:200])
        return FAILED
    _finish(db, job, DONE)
    audit.record(db, actor="worker", action="job.done", result="allowed", project_code=job.project_code,
                 job_id=job.id, kind=job.kind, attempts=job.attempts)
    return DONE


def run_once(db: Session, worker_id: str, lease_seconds: int = DEFAULT_LEASE_SECONDS,
             kinds: Sequence[str] | None = None) -> str | None:
    job = claim(db, worker_id, lease_seconds, kinds)
    return run(db, job) if job else None


def retry(db: Session, job_id: int) -> Job | None:
    """把失败的任务重新排队（管理员操作，调用方写审计）。"""
    job = db.get(Job, job_id)
    if job is None or job.status != FAILED:
        return None
    job.status, job.attempts, job.run_after, job.last_error = QUEUED, 0, utcnow(), ""
    job.finished_at = None
    db.commit()
    _wake()
    return job


def summary(db: Session) -> dict:
    rows = db.execute(select(Job.kind, Job.status, func.count()).group_by(Job.kind, Job.status)).all()
    out: dict[str, dict[str, int]] = {}
    for kind, status, n in rows:
        out.setdefault(kind, {})[status] = n
    return out


# ---- 内置任务 ----

@handler("system.selfcheck")
def _selfcheck(payload: dict, ctx: JobContext) -> None:
    """worker 自检：能连数据库；启用对象存储时在项目区写入、读回、删除一个测试对象。"""
    from sqlalchemy import text

    from ..core import metrics
    from ..core.db import SessionLocal
    from . import storage

    ok = False
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        if storage.enabled():
            key = f"SELFCHECK/job-{ctx.job_id}"
            body = f"selfcheck {ctx.job_id}".encode()
            storage.put("project", key, body, "text/plain")
            try:
                if storage.get("project", key) != body:
                    raise JobError("对象存储读回内容不一致")
            finally:
                storage.delete("project", key)
        if payload.get("fail"):          # 测试用：模拟失败
            raise JobError("按要求模拟失败", retry=bool(payload.get("retry", True)))
        ok = True
    finally:                             # 结果进指标（每日自检告警用，docs/监控.md）
        metrics.SELFCHECK_OK.set(1 if ok else 0)
        metrics.SELFCHECK_DONE.set_to_current_time()
