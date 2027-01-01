"""后台任务队列：数据库存任务，Redis 只负责唤醒 worker。

- enqueue()：写一条 queued 任务并提交，再往 Redis 推一个唤醒信号（Redis 不可用时 worker 也会定时轮询，不丢任务）。
- claim()：worker 领取一条到期任务。PostgreSQL 上用 FOR UPDATE SKIP LOCKED，多个 worker 同时领取也不会重复；
  领取后设租期（locked_until），worker 崩溃时租期过后任务会被别的 worker 重新领取。
- 失败按指数退避重试（30 秒、1 分钟、2 分钟……最长 1 小时），超过 max_attempts 次标记 failed 并写审计。
- 处理器必须可重复执行（同一任务可能因超时被执行两次），用 @handler("种类") 注册。
- 总成附录 F.3：用模型的任务（@handler(..., model=True)）在网关判“模型不可用”时不算失败，按 1、2、4、8、16 分钟、
  之后每 30 分钟排队重试，最长 24 小时；超时转失败（last_error=OUTAGE_EXPIRED，发起人收例外卡“重新提交 / 改为手写”）；
  恢复后 release_waiting() 把等待中的一起放出，按入队先后执行。
- #1927 分道：配置 JOB_LONG_KINDS 里的长任务（评测门、批次评测等）走长任务道（LANE_LONG），其余走日常道（LANE_SHORT），
  worker 各道独立领取，长任务占槽时入库、知识审核等日常任务照常执行；同一任务仍靠 SKIP LOCKED 与租期不重复领。
  长任务在执行线程里跑，超过 JOB_LONG_TIMEOUT_SECONDS 秒即结束并记失败（last_error=JobTimeout，不重试）；
  长任务的租期 = 时限 + LONG_LEASE_MARGIN，运行中不被别的 worker 重领，也不无限续租。
- #2110 批量道：配置 JOB_BULK_KINDS 里的批量回扫任务（kb.evidence_fill 等，单条要几分钟模型调用）在 JOB_BULK_WORKERS > 0 时
  走批量道（LANE_BULK），worker 开这么多个线程并发领取，日常道不再领它们，几百条积压不堵入库、交付链任务；为 0 时仍走日常道。
- #2110 租期过期回收：running 任务租期已过（worker 中断或卡住）且已用满 max_attempts 的不再重领，判失败（last_error=LeaseExpired）
  并写 job.failed 审计、计入 cp_jobs_total{status="failed"}（Prometheus 告警）；没用满的照旧重领。
- #2110 去重：active_values() 给回扫查已排队、执行中的同对象任务；dedup_queued()（CLI jobs-dedup）每个对象只留一条排队中的，
  其余判失败（last_error=Cancelled）并写审计，只改任务状态。
- #2142 限时：日常道、补全道、批量道所有种类同样在执行线程里跑，超过 JOB_SHORT_TIMEOUT_SECONDS 秒（默认 900，0 = 关；
  JOB_TIMEOUT_OVERRIDES 按“种类=秒”单独设，0 = 该种类不限）即判失败（JobTimeout，不重试）、释放槽位并写 job.failed 审计；
  限时种类领取时租期设为时限 + LONG_LEASE_MARGIN，不会先被 reap 或被别的 worker 重领；
  cancel()（CLI jobs-cancel）把排队中、执行中的单个任务判失败（Cancelled）并写 job.cancel 审计，只改任务状态，
  卡住的处理器事后跑完也不改回；stuck()（CLI jobs-stuck）列出 running 超过阈值的任务供看门狗告警。
- #2343 自愈：JobTimeout 继承 BaseException，处理器里的 except Exception 吞不掉注入的超时（#1722 环境 K：孤立线程吞掉超时后
  一直占着网关并发位，知识道全排在网关里）；超时后仍不结束的线程记为僵死线程（orphan_count()，指标 cp_jobs_orphan_threads），
  每 TIMEOUT_GRACE 秒再注入一次；僵死线程数达到 JOB_ORPHAN_MAX（默认 3，0 = 不自退）时 worker 停止领取并退出，由 compose restart 拉起。
- payload 只放编号、对象键等引用（最多 4KB），不放客户原文；last_error 只记错误类型和 JobError 的说明，不记异常原文。
"""
from __future__ import annotations

import contextvars
import ctypes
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
LANE_LONG, LANE_SHORT, LANE_BULK = "long", "short", "bulk"   # #1927 任务道；#2110 批量道
LANE_FILL = "fill"                                # #2106 知识补全道：JOB_FILL_KINDS 由 JOB_FILL_WORKERS 个线程并行领取
LEASE_EXPIRED = "LeaseExpired: 租期已过仍未完成且已用满重试次数，不再重领"
CANCELLED = "Cancelled: 重复排队，已取消"
CANCELLED_BY_ADMIN = "Cancelled: 管理员取消"
LONG_LEASE_MARGIN = 300                           # 长任务租期比时限多出的秒数（时限到了由本 worker 自己判失败）
TIMEOUT_GRACE = 10                                # 超时后等处理器线程收尾的秒数
MODEL_KINDS: set[str] = set()                    # 用模型的任务种类（Agent 起草与重写、notes.anchor / points、import.match、提示栏、问答）

_handlers: dict[str, Callable[[dict, JobContext], None]] = {}
_claim_lock = threading.Lock()   # SQLite（单元测试）没有 SKIP LOCKED，进程内串行领取


class JobTimeout(BaseException):
    """任务超过时限：注入处理器线程使其结束（#1927）。继承 BaseException（#2343），处理器的 except Exception 吞不掉。"""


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


def long_kinds() -> set[str]:
    """走长任务道的种类（配置 JOB_LONG_KINDS，逗号分隔）。"""
    from ..core.config import get_settings

    return {k.strip() for k in get_settings().job_long_kinds.split(",") if k.strip()}


def fill_workers() -> int:
    from ..core.config import get_settings

    return max(int(get_settings().job_fill_workers), 0)


def fill_kinds() -> set[str]:
    """#2106：走知识补全道的种类；JOB_FILL_WORKERS=0 时为空（回到日常道），长任务道的种类不重复归入。"""
    from ..core.config import get_settings

    if not fill_workers():
        return set()
    return {k.strip() for k in get_settings().job_fill_kinds.split(",") if k.strip()} - long_kinds()


def long_timeout() -> int:
    from ..core.config import get_settings

    return max(int(get_settings().job_long_timeout_seconds), 1)


def short_timeout() -> int:
    from ..core.config import get_settings

    return max(int(get_settings().job_short_timeout_seconds), 0)


# #2142 试用机实测（12-24 近 7 天 done 最长耗时：kb.source_fill_backfill 2315 秒、kb.sample_agent 远超 900 秒）：
# 正常就要跑过默认 900 秒的种类在代码里单独设时限，.env 的 JOB_TIMEOUT_OVERRIDES 为空也生效，设了的优先。
# #2560：kb.ingest_run 逐批串行跑回传目录（一轮可达几十批）、kb.gap_week 周汇总含联网找源与推荐 Agent，都常跑过 900 秒。
BUILTIN_TIMEOUTS: dict[str, int] = {"kb.source_fill_backfill": 3600, "kb.sample_agent": 3600,
                                  "kb.defect_estimate": 3600, "kb.ingest_run": 3600, "kb.gap_week": 3600}


def job_timeout(kind: str) -> int:
    """#2142：该种类的执行时限（秒，0 = 不限）。长任务道按 JOB_LONG_TIMEOUT_SECONDS；JOB_TIMEOUT_OVERRIDES（种类=秒）单独设的优先；
    其余（日常道、补全道、批量道所有种类）按 JOB_SHORT_TIMEOUT_SECONDS（默认 900）。"""
    from ..core.config import get_settings

    if kind in long_kinds():
        return long_timeout()
    for item in get_settings().job_timeout_overrides.split(","):
        k, _, v = item.partition("=")
        if k.strip() == kind and v.strip().isdigit():
            return int(v.strip())
    if kind in BUILTIN_TIMEOUTS:
        return BUILTIN_TIMEOUTS[kind]
    return short_timeout()


# #2142：单条要跑很久的模型类任务固定走批量道（并发上限 = JOB_BULK_WORKERS），不占日常道唯一槽位饿死回扫；
# .env 的 JOB_BULK_KINDS 只写了 kb.evidence_fill 也生效。
# #2468：kb.source_fill_backfill 每个回传批次一条、单条可跑满 3600 秒，留在日常道会把晋级、刷新等日常任务堵上几十小时。
# #2560：kb.ingest_run、kb.gap_week 误入日常道撞 900 秒超时、占死唯一槽位，投料（kb.parse、kb.deid）排不上，一并归批量道。
BUILTIN_BULK_KINDS: frozenset[str] = frozenset({"kb.sample_agent", "kb.source_fill_backfill",
                                                "kb.ingest_run", "kb.gap_week"})


def bulk_kinds() -> set[str]:
    """走批量道的种类（配置 JOB_BULK_KINDS + BUILTIN_BULK_KINDS）；JOB_BULK_WORKERS 为 0 时不分批量道，返回空集。"""
    from ..core.config import get_settings

    s = get_settings()
    if int(s.job_bulk_workers) <= 0:
        return set()
    return ({k.strip() for k in s.job_bulk_kinds.split(",") if k.strip()} | BUILTIN_BULK_KINDS) - long_kinds()


def bulk_workers() -> int:
    from ..core.config import get_settings

    return max(int(get_settings().job_bulk_workers), 0) if bulk_kinds() else 0


def reap_expired(db: Session, kinds: Sequence[str] | None = None) -> int:
    """#2110：租期已过、已用满 max_attempts 的 running 任务判失败并告警，不再重领（否则 max_attempts=1 的长任务被无限重领）。"""
    q = select(Job).where(Job.status == RUNNING, Job.locked_until < utcnow(), Job.attempts >= Job.max_attempts)
    if kinds:
        q = q.where(Job.kind.in_(list(kinds)))
    if db.get_bind().dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)     # 多个 worker 同时回收不重复判、不重复审计
    rows = list(db.scalars(q))
    if not rows:
        db.rollback()
    for job in rows:
        _finish(db, job, FAILED, LEASE_EXPIRED)
        metrics.JOBS.labels(job.kind, FAILED).inc()
        audit.record(db, actor="worker", action="job.failed", result="error", project_code=job.project_code,
                     job_id=job.id, kind=job.kind, attempts=job.attempts, error="LeaseExpired")
    return len(rows)


def _payload_value(job: Job, key: str) -> object:
    try:
        v = json.loads(job.payload or "{}").get(key)
    except (ValueError, AttributeError):
        return None
    return v if isinstance(v, (int, str)) else None


def active_values(db: Session, kind: str, key: str) -> set:
    """#2110：某种类排队中、执行中的任务 payload[key] 取值集合（回扫入队前排除，避免重复排）。"""
    rows = db.scalars(select(Job).where(Job.kind == kind, Job.status.in_((QUEUED, RUNNING))))
    return {v for j in rows if (v := _payload_value(j, key)) is not None}


def dedup_queued(db: Session, kind: str, key: str, *, actor: str, dry_run: bool = False) -> dict[str, int]:
    """#2110：每个 payload[key] 只留一条排队中的任务（已有执行中的就一条不留），其余判失败（Cancelled）并写审计。
    只改 jobs 表状态，不碰业务数据；审计只记种类、键名和计数。"""
    rows = list(db.scalars(select(Job).where(Job.kind == kind, Job.status.in_((QUEUED, RUNNING))).order_by(Job.id)))
    seen = {v for j in rows if j.status == RUNNING and (v := _payload_value(j, key)) is not None}
    kept = cancelled = 0
    for job in rows:
        if job.status != QUEUED:
            continue
        v = _payload_value(job, key)
        if v is None or v not in seen:
            if v is not None:
                seen.add(v)
            kept += 1
            continue
        cancelled += 1
        if not dry_run:
            job.status, job.locked_until, job.finished_at, job.last_error = FAILED, None, utcnow(), CANCELLED
    if not dry_run:
        db.commit()
        audit.record(db, actor=actor, action="job.dedup", result="allowed", kind=kind, key=key, kept=kept,
                     cancelled=cancelled)
    return {"kept": kept, "cancelled": cancelled}


def cancel(db: Session, job_id: int, *, actor: str) -> Job | None:
    """#2142：把排队中或执行中的单个任务判失败（Cancelled）并写审计；只改 jobs 表状态。已结束或不存在返回 None。"""
    job = db.get(Job, job_id)
    if job is None or job.status not in (QUEUED, RUNNING):
        return None
    was = job.status
    _finish(db, job, FAILED, CANCELLED_BY_ADMIN)
    audit.record(db, actor=actor, action="job.cancel", result="allowed", project_code=job.project_code,
                 job_id=job.id, kind=job.kind, was=was, attempts=job.attempts)
    return job


def stuck(db: Session, minutes: int) -> list[Job]:
    """#2142：running 超过阈值的任务（看门狗告警用）。阈值取 minutes 与该种类自身时限中较大的，长任务正常跑不误报。"""
    now = utcnow()
    out = []
    for job in db.scalars(select(Job).where(Job.status == RUNNING).order_by(Job.id)):
        own = job_timeout(job.kind)
        limit = max(minutes * 60, own + TIMEOUT_GRACE) if own else minutes * 60
        if job.started_at is not None and (now - aware(job.started_at)).total_seconds() > limit:
            out.append(job)
    return out


def claim(db: Session, worker_id: str, lease_seconds: int = DEFAULT_LEASE_SECONDS,
          kinds: Sequence[str] | None = None, lane: str | None = None) -> Job | None:
    """领取一条到期任务（含租期已过的 running 任务），返回时已提交为 running。kinds 限定只领这些种类；
    lane=LANE_LONG 只领长任务（租期按时限放长），LANE_FILL 只领知识补全道种类（#2106），LANE_BULK 只领批量道种类，LANE_SHORT 只领其余种类，None 不分道。
    租期已过且已用满重试次数的 running 任务先判失败（reap_expired，#2110），不再重领。"""
    reap_expired(db, kinds)
    now = utcnow()
    retryable = Job.attempts < Job.max_attempts
    due = or_(and_(Job.status == QUEUED, Job.run_after <= now),
              and_(Job.status == RUNNING, Job.locked_until < now, retryable))
    q = select(Job).where(due).order_by(Job.run_after, Job.id).limit(1)
    if kinds:
        q = q.where(Job.kind.in_(list(kinds)))
    if lane is not None:
        longs = sorted(long_kinds())
        if lane == LANE_LONG:
            if not longs:
                return None
            q = q.where(Job.kind.in_(longs))
        elif lane == LANE_FILL:
            fills = sorted(fill_kinds())
            if not fills:
                return None
            q = q.where(Job.kind.in_(fills))
        elif lane == LANE_BULK:
            bulk = sorted(bulk_kinds())
            if not bulk:
                return None
            q = q.where(Job.kind.in_(bulk))
        elif other := sorted(set(longs) | bulk_kinds() | fill_kinds()):
            q = q.where(Job.kind.not_in(other))
    postgres = db.get_bind().dialect.name == "postgresql"
    if postgres:
        q = q.with_for_update(skip_locked=True)
    with _claim_lock if not postgres else _nullctx():
        job = db.scalars(q).first()
        if job is None:
            db.rollback()
            return None
        if limit := job_timeout(job.kind):         # 限时种类租期覆盖时限（#1927 长任务、#2142 其余），到时由本 worker 判失败
            lease_seconds = max(lease_seconds, limit + LONG_LEASE_MARGIN)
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


def _rate_limited(e: BaseException) -> bool:
    from . import gateway

    return isinstance(e, gateway.RateLimited)


def _rate_wait(db: Session, job: Job, error: str) -> str:
    """#2517：模型限流（日常道遇冷却期直接抛 RateLimited）：不消耗重试次数，按网关共享冷却截止（至少 30 秒）再排队。"""
    from . import gateway

    job.attempts = max(job.attempts - 1, 0)
    job.status, job.locked_until, job.last_error = QUEUED, None, error[:200]
    wait = max(gateway.rate_cool_left(), 30.0)
    job.run_after = utcnow() + timedelta(seconds=wait)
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


def expired_all(db: Session) -> list[Job]:
    """全部等满 24 小时转失败、还没处理的任务（按编号）；“我的任务”一次读齐后按发起人分。"""
    return list(db.scalars(select(Job).where(Job.status == FAILED, Job.last_error == OUTAGE_EXPIRED).order_by(Job.id)))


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


def _call_with_timeout(fn: Callable[[dict, JobContext], None], payload: dict, ctx: JobContext, timeout: int) -> None:
    """在执行线程里跑处理器，超过 timeout 秒向它注入 JobTimeout 并抛出（#1927）。处理器卡在不可中断的调用里时，
    最多再等 TIMEOUT_GRACE 秒就放弃等待，任务照样判失败、释放槽位（处理器必须可重复执行，孤立线程的写入不改任务状态）。"""
    box: dict[str, BaseException] = {}

    def target() -> None:
        try:
            fn(payload, ctx)
        except BaseException as e:  # noqa: BLE001  交回调用线程处理
            box["error"] = e

    # #2517：带上调用线程的上下文（批量道设的“可等 429 冷却”等），新线程默认是空上下文
    t = threading.Thread(target=contextvars.copy_context().run, args=(target,), name=f"job-{ctx.job_id}", daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        _inject(t)
        t.join(TIMEOUT_GRACE)
        if t.is_alive():                         # #2343：仍不结束的记为僵死线程，计数、定期再注入
            _track_orphan(t)
        raise JobTimeout()
    if "error" in box:
        raise box["error"]


def run(db: Session, job: Job) -> str:
    """执行一条已领取的任务，返回最终状态（done / queued 等待重试 / failed）。"""
    kind, start = job.kind, time.perf_counter()
    status = _run(db, job)
    metrics.JOBS.labels(kind, status).inc()
    metrics.JOB_LATENCY.labels(kind).observe(time.perf_counter() - start)
    return status


def _cancelled(db: Session, job: Job) -> bool:
    """#2142：任务执行期间被 cancel() 判了失败（别的会话改的），重读后返回 True，调用方不再改写状态。"""
    db.refresh(job)
    return job.status == FAILED and (job.last_error or "").startswith("Cancelled")


_orphans: dict[threading.Thread, float] = {}   # #2343 僵死线程 → 上次注入 JobTimeout 的时刻
_orphans_lock = threading.Lock()


def _inject(t: threading.Thread) -> None:
    ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(t.ident or 0), ctypes.py_object(JobTimeout))


def _track_orphan(t: threading.Thread) -> None:
    with _orphans_lock:
        _orphans[t] = time.monotonic()
    orphan_count()


def orphan_count() -> int:
    """#2343：超时后仍未结束的处理器线程数（同时更新 cp_jobs_orphan_threads）；还活着的每 TIMEOUT_GRACE 秒再注入一次超时。"""
    now = time.monotonic()
    with _orphans_lock:
        for t, at in list(_orphans.items()):
            if not t.is_alive():
                del _orphans[t]
            elif now - at >= TIMEOUT_GRACE:
                _inject(t)
                _orphans[t] = now
        n = len(_orphans)
    metrics.JOB_ORPHANS.set(n)
    return n


def orphan_max() -> int:
    """#2343：僵死线程达到这个数 worker 自退出（JOB_ORPHAN_MAX，0 = 不自退）。"""
    from ..core.config import get_settings

    return max(0, get_settings().job_orphan_max)


def _run(db: Session, job: Job) -> str:
    fn = _handlers.get(job.kind)
    ctx = JobContext(job_id=job.id, kind=job.kind, attempt=job.attempts, project_code=job.project_code,
                     created_by=job.created_by)
    model = job.kind in MODEL_KINDS
    limit = job_timeout(job.kind)
    if model and _model_down(None):
        return _outage(db, job)
    try:
        if fn is None:
            raise JobError(f"没有处理器：{job.kind}", retry=False)
        payload = json.loads(job.payload or "{}")
        if limit:
            _call_with_timeout(fn, payload, ctx, limit)
        else:
            fn(payload, ctx)
    except (Exception, JobTimeout) as e:  # noqa: BLE001
        db.rollback()
        if _cancelled(db, job):                  # #2142：执行中被取消，不改回
            return FAILED
        if isinstance(e, JobTimeout):            # 超时即失败，不重试、不续租
            e = JobError(f"超过 {limit} 秒未完成，已结束", retry=False)
            error = f"JobTimeout: {e}"
        elif _rate_limited(e):                   # #2517：撞限流不耗重试次数，冷却期过后再领
            return _rate_wait(db, job, f"RateLimited: {e}")
        elif model and _model_down(e):
            return _outage(db, job)
        else:
            error = f"{type(e).__name__}: {e}" if isinstance(e, JobError) else type(e).__name__
        retry = getattr(e, "retry", True)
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
    if _cancelled(db, job):
        return FAILED
    _finish(db, job, DONE)
    audit.record(db, actor="worker", action="job.done", result="allowed", project_code=job.project_code,
                 job_id=job.id, kind=job.kind, attempts=job.attempts)
    return DONE


def run_once(db: Session, worker_id: str, lease_seconds: int = DEFAULT_LEASE_SECONDS,
             kinds: Sequence[str] | None = None, lane: str | None = None) -> str | None:
    from . import gateway

    job = claim(db, worker_id, lease_seconds, kinds, lane)
    if not job:
        return None
    with gateway.cool_wait(lane in (LANE_BULK, LANE_LONG, LANE_FILL)):   # #2517：只有这几道睡在 429 冷却上
        return run(db, job)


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
