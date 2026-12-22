"""六期 A195（#1439）：“我的任务”待办表（迁移 0102）。规则与来源注册表在 app/project/my_tasks.py。

- 写入：每人每个来源（my_tasks.SOURCES）一行，payload 为该来源算出的待办，deps 为计算时读到的各表及其版本号。
  读到哪些表不手工登记：计算时挂在连接上记下 SELECT 涉及的表（_once 共用的读取也回放它的表）。
  审计表按动作记（ext:audit:<动作>，按 action = / IN 过滤时）；对象存储等不在库里的数据用 ext:<名>，写的一方 bump 同名。
- 过期：任一依赖表的版本变了（业务会话提交后按改动的表加 1）、北京日期变了、设置变了、或超过兜底时长（tasks_store_ttl_seconds）。
- 增量：worker 每轮扫描发现表版本变了，经 jobs.enqueue() 排一个 tasks.refresh，只重算过期的来源；兜底时长到了也排一次（定时全量兜底）。
- 读路径（summary）：只查待办表；个别来源还没被 worker 刷到时当场只重算这几类再写回，口径与现算一致。
不记原文：表里只有界面上本来就显示的卡片字段；审计、应用日志只记条数。项目删除时整表清空（重算即可）。
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta

from sqlalchemy import Engine, delete, event, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import Base, engine, utcnow
from ..models.tasks import TaskItem, TaskTableVersion
from ..services import jobs

log = logging.getLogger(__name__)

REFRESH_JOB = "tasks.refresh"
IGNORE = frozenset({"jobs", "llm_usage", "task_items", "task_table_versions", "task_returns", "alembic_version"})
_DIRTY = "task_store_dirty"
_TABLE_RE = re.compile(r'\b(?:FROM|JOIN)\s+"?([A-Za-z_][A-Za-z0-9_]*)"?', re.I)
_AUDIT_BY_ACTION = re.compile(r"audit_logs\.action\s*(?:=|IN\b)", re.I)
_AUDIT_LOOSE = re.compile(r"audit_logs\.action\s*(?:!=|<>|NOT\b|LIKE\b)", re.I)
_CAPTURE: ContextVar[set[str] | None] = ContextVar("task_store_capture", default=None)


# ---------- 读到哪些表 ----------

@event.listens_for(Engine, "before_cursor_execute")
def _seen(conn, cursor, statement, parameters, context, executemany) -> None:  # noqa: ANN001, ARG001
    s = _CAPTURE.get()
    if s is not None:
        tables = set(_TABLE_RE.findall(statement))
        if AUDIT in tables:                          # 审计表每个请求都在写：按动作记依赖，只认这几类动作的新记录
            acts = _audit_actions(statement, context)
            if acts:
                tables.discard(AUDIT)
                tables.update(audit_dep(a) for a in acts)
        s.update(tables)


def _audit_actions(statement: str, context) -> set[str]:  # noqa: ANN001
    """读审计表时按 action = / IN 过滤的动作名；有 !=、NOT、LIKE 或取不到参数的，按整表算（返回空）。"""
    if not _AUDIT_BY_ACTION.search(statement) or _AUDIT_LOOSE.search(statement):
        return set()
    acts: set[str] = set()
    for params in getattr(context, "compiled_parameters", None) or ():
        for k, v in params.items():
            if re.fullmatch(r"action(?:_\d+)+", k):
                acts.update(x for x in (v if isinstance(v, (list, tuple)) else [v]) if isinstance(x, str))
    return acts


@contextmanager
def capture() -> Iterator[set[str]]:
    """记下作用域内 SELECT 读到的表；嵌套时内层读到的也算外层的。"""
    outer = _CAPTURE.get()
    seen: set[str] = set()
    token = _CAPTURE.set(seen)
    try:
        yield seen
    finally:
        _CAPTURE.reset(token)
        if outer is not None:
            outer.update(seen)


def note(tables: Iterable[str]) -> None:
    """共用读取（my_tasks._once）命中缓存时，把它当初读到的表记到当前来源名下。"""
    s = _CAPTURE.get()
    if s is not None:
        s.update(tables)


EXT = "ext:"   # 不在数据库里的数据（对象存储里的索引等）：读的来源 note(EXT+名)，写的一方提交后 bump 同名
AUDIT = "audit_logs"


def audit_dep(action: str) -> str:
    return f"{EXT}audit:{action}"


def _deps(seen: set[str]) -> set[str]:
    return {t for t in seen if (t in Base.metadata.tables or t.startswith(EXT)) and t not in IGNORE}


# ---------- 写了哪些表 ----------

def _mark(session: Session, names: Iterable[str]) -> None:
    session.info.setdefault(_DIRTY, set()).update(names)


@event.listens_for(Session, "after_flush")
def _flushed(session: Session, flush_context) -> None:  # noqa: ANN001, ARG001
    changed = [*session.new, *session.deleted, *(o for o in session.dirty if session.is_modified(o, include_collections=False))]
    _mark(session, {o.__table__.name for o in changed if getattr(o, "__table__", None) is not None})   # merge 等无实际改动的不算
    _mark(session, {audit_dep(o.action) for o in session.new if getattr(o, "__tablename__", None) == AUDIT})


@event.listens_for(Session, "do_orm_execute")
def _bulk(state) -> None:  # noqa: ANN001
    if state.is_update or state.is_delete or state.is_insert:
        name = getattr(getattr(state.statement, "table", None), "name", None)
        if name:
            _mark(state.session, {name})


@event.listens_for(Session, "after_commit")
def _committed(session: Session) -> None:
    names = session.info.pop(_DIRTY, set()) - IGNORE
    if names:
        bump(names)


def bump(names: Iterable[str]) -> None:
    """提交后给改动的表加版本号：单独一个短事务、一条 UPDATE，不占业务事务的锁；失败只记类型（兜底时长照样会刷新）。"""
    want = sorted(set(names))
    try:
        with engine.begin() as conn:
            n = conn.execute(update(TaskTableVersion).where(TaskTableVersion.name.in_(want))
                             .values(version=TaskTableVersion.version + 1)).rowcount
            if n < len(want):
                have = set(conn.scalars(select(TaskTableVersion.name).where(TaskTableVersion.name.in_(want))))
                for name in want:
                    if name in have:
                        continue
                    try:
                        with conn.begin_nested():
                            conn.execute(insert(TaskTableVersion).values(name=name, version=1))
                    except IntegrityError:
                        conn.execute(update(TaskTableVersion).where(TaskTableVersion.name == name)
                                     .values(version=TaskTableVersion.version + 1))
    except Exception as e:  # noqa: BLE001
        log.warning("待办表版本号更新失败：%s", type(e).__name__)


def versions(db: Session) -> dict[str, int]:
    try:
        return dict(db.execute(select(TaskTableVersion.name, TaskTableVersion.version)).tuples().all())
    except Exception:  # noqa: BLE001  迁移前的库：一律当作过期，现算
        db.rollback()
        return {}


# ---------- 待办表 ----------

def stamp() -> str:
    """北京日期 + 设置指纹：跨天（分层、超期）或改了设置（权重、上限、开关）一律重算。"""
    from .my_tasks import _utcnow, beijing

    fp = hashlib.sha256(get_settings().model_dump_json().encode()).hexdigest()[:16]
    return f"{beijing(_utcnow()):%Y-%m-%d}/{fp}"


def fresh(row: TaskItem | None, current: dict[str, int], st: str, now: datetime) -> bool:
    if row is None or row.stamp != st:
        return False
    at = row.computed_at if row.computed_at.tzinfo else row.computed_at.replace(tzinfo=now.tzinfo)
    if now - at > timedelta(seconds=get_settings().tasks_store_ttl_seconds):
        return False
    return all(current.get(t, 0) == v for t, v in json.loads(row.deps).items())


def rows(db: Session, user_id: int) -> dict[str, TaskItem]:
    return {r.source: r for r in db.scalars(select(TaskItem).where(TaskItem.user_id == user_id))}


def save(db: Session, user_id: int, have: dict[str, TaskItem], source: str, payload: list[dict],
         deps: set[str], current: dict[str, int], st: str) -> None:
    row = have.get(source)
    if row is None:
        row = have[source] = TaskItem(user_id=user_id, source=source)
        db.add(row)
    row.payload = json.dumps(payload, ensure_ascii=False)
    row.deps = json.dumps({t: current.get(t, 0) for t in sorted(deps)})
    row.stamp = st
    row.computed_at = utcnow()


def purge(db: Session) -> int:
    """项目删除：整表清空（卡片标题带项目代号），各人下次读时或 worker 下一轮重算。"""
    return db.execute(delete(TaskItem)).rowcount or 0


# ---------- worker ----------

_last: dict[str, object] = {}


def scan(db: Session) -> int | None:
    """worker 每轮调用：表版本变了，或距上次全量超过兜底时长，排一个刷新任务（已有排队的不重复排）。"""
    cur = versions(db)
    now = utcnow()
    due = now - _last.get("at", now - timedelta(days=1)) >= timedelta(seconds=get_settings().tasks_store_ttl_seconds)  # type: ignore[operator]
    if cur == _last.get("versions") and not due:
        return None
    from ..models import Job

    if db.scalar(select(Job.id).where(Job.kind == REFRESH_JOB, Job.status == jobs.QUEUED, Job.payload == "{}").limit(1)):
        return None                                    # 只看全量的；读请求排的单人刷新（#1998）不算
    _last["versions"] = cur
    if due:
        _last["at"] = now
    return jobs.enqueue(db, REFRESH_JOB, {}, created_by="system")


def request(db: Session, user_id: int) -> int | None:
    """#1998：读请求遇到过期的来源时排一个只刷本人的刷新（本人或全量的已在排队就不重复排），读请求先给旧数据。"""
    from ..models import Job

    mine = json.dumps({"user_id": user_id}, sort_keys=True)
    if db.scalar(select(Job.id).where(Job.kind == REFRESH_JOB, Job.status == jobs.QUEUED,
                                      Job.payload.in_(["{}", mine])).limit(1)):
        return None
    return jobs.enqueue(db, REFRESH_JOB, {"user_id": user_id}, created_by="system")


@jobs.handler(REFRESH_JOB)
def _refresh(payload: dict, ctx: jobs.JobContext) -> None:  # noqa: ARG001
    """在用账号逐人只重算过期的来源（与人无关的读取共用一次）；payload 带 user_id 的只刷这一人（#1998）。"""
    from ..core.db import SessionLocal
    from ..models import User
    from . import my_tasks as mt

    with SessionLocal() as db:
        q = select(User).where(User.is_active.is_(True)).order_by(User.id)
        if payload.get("user_id"):
            q = q.where(User.id == int(payload["user_id"]))
        users = list(db.scalars(q))
        done = 0
        with mt.shared_reads():
            for u in users:
                done += mt.refresh(db, u)
        log.info("待办表刷新：%d 人，重算 %d 个来源", len(users), done)
