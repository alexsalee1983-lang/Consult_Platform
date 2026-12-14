"""六期 A198（#1442）：通知中心与未读数。

- 通知 = 推送给本人的待办卡，与左栏角标同一口径（六期 C3）：默认只推“今天必须”（含超时升级），
  个人设置选“每张卡都推送”时推全部本人可处理的卡；别人卡住的不推。条目直接取“我的任务”待办表（A195），不另建表。
- 已读按卡记（kind:ref_id[:batch]），存会话所在的 Redis（单测为内存），每人最多 SEEN_CAP 条、保留 SEEN_TTL；
  丢了只会让已办卡重新显示未读，不影响待办本身。不记原文：只存卡的编号。
"""
from __future__ import annotations

import json
import threading

from sqlalchemy.orm import Session

from ..core import sessions
from ..core.permissions import BUSINESS_ROLES, SYS_ADMIN, roles_of
from ..models import User
from . import my_tasks as mt

SEEN_CAP = 500
SEEN_TTL = 30 * 86400
LIST_LIMIT = 50

_mem: dict[int, list[str]] = {}
_lock = threading.Lock()


def key(t: mt.Task) -> str:
    return f"{t.kind}:{t.ref_id}" + (f":{t.batch}" if t.batch else "")


def _redis():  # noqa: ANN202
    return getattr(sessions.get_store(), "r", None)


def seen(user_id: int) -> list[str]:
    r = _redis()
    if r is None:
        with _lock:
            return list(_mem.get(user_id, []))
    raw = r.get(f"notify_seen:{user_id}")
    return json.loads(raw) if raw else []


def mark_read(user_id: int, keys: list[str]) -> None:
    """把这些卡记为已读（新的排在后面，超过上限丢最早的）。"""
    old = [k for k in seen(user_id) if k not in set(keys)]
    new = (old + list(dict.fromkeys(keys)))[-SEEN_CAP:]
    r = _redis()
    if r is None:
        with _lock:
            _mem[user_id] = new
        return
    r.set(f"notify_seen:{user_id}", json.dumps(new), ex=SEEN_TTL)


def pushed(db: Session, user: User) -> list[mt.Task]:
    """推送给本人的卡（按“我的任务”排序，同一张卡只出一次）。无业务角色、非系统管理员的没有。"""
    if not roles_of(db, user.id) & (set(BUSINESS_ROLES) | {SYS_ADMIN}):
        return []
    tasks = [t for t in mt.summary(db, user)["tasks"] if not t.blocked]
    if (user.notify_mode or "urgent") != "all":
        tasks = [t for t in tasks if t.layer == "today"]
    out: dict[str, mt.Task] = {}
    for t in tasks:
        out.setdefault(key(t), t)
    return list(out.values())


def state(db: Session, user: User) -> tuple[list[mt.Task], set[str], int]:
    """(推送的卡, 已读集合, 未读数)。"""
    tasks = pushed(db, user)
    read = set(seen(user.id))
    return tasks, read, sum(key(t) not in read for t in tasks)


def unread(db: Session, user: User) -> int:
    return state(db, user)[2]
