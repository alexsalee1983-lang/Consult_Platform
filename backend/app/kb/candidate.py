"""候选影子期（三期 B24①）：自动发布的知识先当候选，只用于评测和影子检索，达标后才进交付。

- 进入候选：B10（autopublish）、B11（agent_review）自动发布通过时，KB_CANDIDATE_SHADOW 开启（默认）就调 stage()：
  切好检索切片、排向量化，status=candidate、记 candidate_since；不改条目的 current_version_id，
  交付侧（search 默认、工具、导出）继续用旧的已发布版本（若有）。人工审核后发布不经这里，照旧直接发布。
- 晋级：promote_due()（#2248 起 worker 每小时排 kb.candidate_promote 任务，已有没做完的不重复排、同一时刻只跑一轮；应急 python -m app.cli kb-candidate-promote [--dry-run]）
  逐个看候选：抽检判不通过 → 退回人工审核（return_to_review）；抽检还没判 → 等；
  满期（依据层 KB_CANDIDATE_DAYS_BASIS 天，默认 1，#2496；其余层 KB_CANDIDATE_DAYS 天）、自动发布未暂停 → 晋级（review.publish，切换现行版本、旧版本已替代）。
  每轮扫描顺带把抽检待判、适用 Agent 抽检（平台核验）且不在队列里的候选补排 kb.sample_agent（#2248，不等每日补排）。
- 去向（#2248，同 #2186 口径）：route_all() 给每条候选一个去向（ROUTES 之一），各去向之和 == 候选总数、无去向 == 0，
  条数随 kb.candidate_scan 审计记下（看门狗与日报读它）。
  使用反馈“不对 / 过时”：main 上还没有这类反馈表（B13 只有交付件删引用的待复查），有了以后在 _blocked_by_feedback 里加。
- 审计只记编号、计数和结论，不记正文。
"""
from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import ColumnElement, and_, delete, select, text
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.db import aware, utcnow
from ..models import KbChunk, KbVersion
from ..services import jobs
from . import review as rv

STATUS = "candidate"
JOB = "kb.candidate_promote"
_LOCK_ID = 774_201_003      # 候选扫描专用 advisory lock 编号（审计链 774_201_002、迁移 774_201_001）
_local_lock = threading.Lock()
ROUTES = {"promote": "满期晋级", "wait_days": "候选期未满，满期自动晋级", "agent_sample": "知识审核 Agent 抽检",
          "manual_sample": "知识专家抽检卡（超 3 天进入库例外清单）", "suspended": "自动发布暂停中，恢复后晋级",
          "return": "抽检不通过，退回人工审核", "superseded": "已有更新版本，作废", "retired": "条目已下线，不晋级"}
SAMPLE_OVERDUE_DAYS = 3     # 六期 B88（#2119）：候选抽检 pending 超 3 天，派知识专家抽检卡并列入入库例外清单


def sample_overdue() -> ColumnElement[bool]:
    """候选抽检超时（与“我的任务”抽检卡、例外清单同口径）：候选、sample_state=pending、进入候选超 3 天。
    抽检口径不变（Agent 拿不准、校准抽中、Agent 审核发布都留人工）；判了（passed / failed）即出队，卡自动关闭。"""
    return and_(KbVersion.status == STATUS, KbVersion.sample_state == "pending",
                KbVersion.candidate_since <= utcnow() - timedelta(days=SAMPLE_OVERDUE_DAYS))


def enabled() -> bool:
    return get_settings().kb_candidate_shadow


def stage(db: Session, v: KbVersion, actor: str) -> None:
    """把通过自动审核的版本落为候选（调用前审核记录、auto_review、sample_state 已写好）。"""
    chunks = rv.make_chunks(db, v)
    rv.supersede_candidates(db, v)
    v.status, v.candidate_since, v.candidate_result = STATUS, utcnow(), ""
    v.effective_date = v.effective_date or datetime.now(timezone.utc).date()
    db.commit()
    audit.record(db, actor=actor, action="kb.candidate", result="allowed", doc_id=v.item.doc_id, version=v.version,
                 chunks=chunks, auto_review=v.auto_review)
    from .search import enqueue_embedding          # 候选也要向量化，影子检索和评测才查得到

    enqueue_embedding(db, v.id, created_by=v.submitted_by or actor)


def return_to_review(db: Session, v: KbVersion, actor: str, reason: str) -> None:
    """抽检不通过：退回人工两项审核队列（in_review），删掉候选切片；人工发布时重新切片。
    #2243：会话不在提交后过期，先从库里重读状态；已被别的任务驳回、发布的不再改回在审。"""
    db.refresh(v, ["status"])
    if v.status != STATUS:
        return
    db.execute(delete(KbChunk).where(KbChunk.version_id == v.id))
    v.status, v.candidate_result = "in_review", "returned"
    db.commit()
    audit.record(db, actor=actor, action="kb.candidate_return", result="allowed", doc_id=v.item.doc_id,
                 version=v.version, reason=reason)


def _blocked_by_feedback(db: Session, v: KbVersion) -> bool:  # noqa: ARG001
    """使用反馈“不对 / 过时”：反馈表还没建（另开单），先不拦。"""
    return False


@contextmanager
def scan_lock(db: Session) -> Iterator[bool]:
    """候选扫描同一时刻只跑一轮（worker 任务与 CLI 应急并发时）：PostgreSQL 用会话级 advisory lock，其他用进程内锁。
    锁拿在一条专用连接上、加锁解锁同一连接：扫描中途 commit 会把 Session 的连接还回连接池，
    若在 Session 上加锁，解锁可能落到另一条连接、锁随池里的连接泄漏，之后每轮都判“在跑”（#2248 CI PG 片）。"""
    bind = db.get_bind()
    if bind.dialect.name == "postgresql":
        engine = getattr(bind, "engine", bind)
        with engine.connect() as conn:
            got = bool(conn.scalar(text("SELECT pg_try_advisory_lock(:id)"), {"id": _LOCK_ID}))
            conn.commit()
            try:
                yield got
            finally:
                if got:
                    conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": _LOCK_ID})
                    conn.commit()
        return
    got = _local_lock.acquire(blocking=False)
    try:
        yield got
    finally:
        if got:
            _local_lock.release()


@dataclass
class PromoteReport:
    promoted: list[str] = field(default_factory=list)      # doc_id vN
    returned: list[str] = field(default_factory=list)
    superseded: list[str] = field(default_factory=list)
    waiting: list[str] = field(default_factory=list)       # 天数未满、抽检未判、自动发布暂停中
    dry_run: bool = False
    locked: bool = False                                   # 另一轮扫描在跑，本轮没动
    sample_enqueued: int = 0                               # 本轮补排 Agent 抽检的候选数

    def counts(self) -> dict:
        return {k: len(getattr(self, k)) for k in ("promoted", "returned", "superseded", "waiting")}


def candidates(db: Session) -> list[KbVersion]:
    return list(db.scalars(select(KbVersion).where(KbVersion.status == STATUS).order_by(KbVersion.id)))


def _route(db: Session, v: KbVersion, now: datetime, days: int, agent_on: bool, suspended: dict[str, bool]) -> str:
    from . import agent_sample, autopublish

    if v.item.retired:
        return "retired"
    if any(o.version > v.version and o.status in ("published", STATUS) for o in v.item.versions):
        return "superseded"
    if v.sample_state == "failed" or _blocked_by_feedback(db, v):
        return "return"
    if v.sample_state == "pending":
        return "agent_sample" if agent_on and agent_sample.eligible(v) else "manual_sample"
    kind = v.auto_review or autopublish.PLATFORM
    if suspended.get(kind):
        return "suspended"
    due = v.candidate_since is None or aware(v.candidate_since) + timedelta(days=days) <= aware(now)
    return "promote" if due else "wait_days"


def days_for(v: KbVersion) -> int:
    """#2496：候选影子期按层取天数。依据层取 KB_CANDIDATE_DAYS_BASIS 与 KB_CANDIDATE_DAYS 的较小值
    （只缩短不延长：试用、生产 KB_CANDIDATE_DAYS=0 时依据层仍是 0）。"""
    from . import meta

    s = get_settings()
    if v.item.doc_type in meta.KNOWLEDGE_LAYERS["依据"]:
        return min(s.kb_candidate_days_basis, s.kb_candidate_days)
    return s.kb_candidate_days


def route_all(db: Session, now: datetime | None = None) -> dict[int, str]:
    """#2248：每条候选 → 去向（ROUTES 之一）。抽检待判的：适用 Agent 抽检（平台核验、开关开、校准达标、Agent 没下过
    “拿不准”）走 Agent，其余进知识专家抽检卡（超 3 天进入库例外清单，见 sample_overdue）。"""
    from . import agent_sample, autopublish

    now = now or utcnow()
    agent_on = agent_sample.enabled(db)[0]
    cache: dict[str, bool] = {}
    out: dict[int, str] = {}
    for v in candidates(db):
        kind = v.auto_review or autopublish.PLATFORM
        if kind not in cache:
            cache[kind] = autopublish.suspended(db, kind)
        out[v.id] = _route(db, v, now, days_for(v), agent_on, cache)
    return out


def routes(db: Session, now: datetime | None = None) -> dict:
    """按去向报条数；none 恒为 0，total 为候选总数（同 #2186 不变式）。"""
    got = route_all(db, now)
    by = {k: 0 for k in ROUTES}
    for r in got.values():
        by[r] += 1
    total = len(candidates(db))
    return {"total": total, "none": total - sum(by.values()), "by_route": by}


def _requeue_samples(db: Session, actor: str, route: dict[int, str]) -> int:
    """抽检待判、走 Agent 抽检、不在排队 / 执行中任务里的候选补排 kb.sample_agent。"""
    from . import agent_sample

    busy = agent_sample.active_ids(db)
    ids = [vid for vid, r in route.items() if r == "agent_sample" and vid not in busy]
    if ids:
        agent_sample.enqueue(db, actor, ids)
    return len(ids)


def promote_due(db: Session, *, actor: str = "platform", dry_run: bool = False,
                now: datetime | None = None) -> PromoteReport:
    if dry_run:
        return _promote(db, actor, True, now)
    with scan_lock(db) as got:
        if not got:
            audit.record(db, actor=actor, action="kb.candidate_scan", result="blocked", reason="locked")
            return PromoteReport(locked=True)
        return _promote(db, actor, False, now)


def _promote(db: Session, actor: str, dry_run: bool, now: datetime | None) -> PromoteReport:
    from . import autopublish

    now = now or utcnow()
    s = get_settings()
    out = PromoteReport(dry_run=dry_run)
    for v in candidates(db):
        label = f"{v.item.doc_id} v{v.version}"
        if v.item.retired:
            continue
        newer = [o for o in v.item.versions if o.version > v.version and o.status in ("published", STATUS)]
        if newer:
            out.superseded.append(label)
            if not dry_run:
                v.status, v.candidate_result = "superseded", "superseded"
                db.commit()
            continue
        if v.sample_state == "failed" or _blocked_by_feedback(db, v):
            out.returned.append(label)
            if not dry_run:
                return_to_review(db, v, actor, "sample_failed")
            continue
        days = days_for(v)
        due = v.candidate_since is None or aware(v.candidate_since) + timedelta(days=days) <= aware(now)
        if not due or v.sample_state == "pending" or autopublish.suspended(db, v.auto_review or autopublish.PLATFORM):
            out.waiting.append(label)
            continue
        out.promoted.append(label)
        if not dry_run:
            v.candidate_result = "promoted"
            rv.publish(db, v)
            audit.record(db, actor=actor, action="kb.candidate_promote", result="allowed", doc_id=v.item.doc_id,
                         version=v.version, days=days, sample_state=v.sample_state)
    if not dry_run:
        route = route_all(db, now)
        out.sample_enqueued = _requeue_samples(db, actor, route)
        by = {k: 0 for k in ROUTES}
        for r in route.values():
            by[r] += 1
        audit.record(db, actor=actor, action="kb.candidate_scan", result="allowed", days=s.kb_candidate_days,
                     days_basis=s.kb_candidate_days_basis, **out.counts(),
                     sample_enqueued=out.sample_enqueued, routes=by)
    return out


def enqueue(db: Session) -> int | None:
    """每小时计划任务（#2248，原每日）：已有没做完的不重复排。"""
    from ..models import Job

    pending = db.scalar(select(Job.id).where(Job.kind == JOB, Job.status.in_((jobs.QUEUED, jobs.RUNNING))).limit(1))
    if pending is not None:
        return None
    return jobs.enqueue(db, JOB, {}, created_by="platform", max_attempts=1)


@jobs.handler(JOB, with_db=True)
def _job(db: Session, payload: dict, ctx: jobs.JobContext) -> None:  # noqa: ARG001
    promote_due(db)
