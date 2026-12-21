"""六期 #1859（总成附录 F.4）：多人编辑“正在编辑”在线状态。

按（项目、对象类型、对象编号、段落键）登记谁正在编辑；只在本进程内存里，TTL 到期自动消失，不建表、不占迁移号。
只提示不阻止：保存仍走各自接口与乐观锁（409），与这里互不依赖。
只存显示名与时间，不存正文；不记审计（心跳式续期，不是业务动作）。
变化（新登记、释放、过期）让 version() 变，推送通道快照带上它，各页收到 changed{tables:["presence"]} 再取列表。
多进程部署下各进程各记各的：同一段落的多人若落到不同进程会互相看不到，只是少一条提示，不影响保存。
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

TABLE = "presence"
TTL_SECONDS = 60
MAX_ENTRIES = 5000          # 全进程上限，防止乱登记吃内存
KIND_RE = r"^[a-z][a-z0-9_]{0,31}$"
OBJ_RE = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"
SECTION_RE = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$"

Key = tuple[str, str, str, str, int]   # 项目、类型、对象、段落、账号


class Full(Exception):
    """登记数已满。"""


_lock = threading.Lock()
_entries: dict[Key, tuple[str, float, float]] = {}   # → (显示名, 开始, 到期)
_version = 0
_clock: Callable[[], float] = time.time


def set_clock(fn: Callable[[], float] | None) -> None:
    """测试用：替换时钟；None 恢复。"""
    global _clock
    _clock = fn or time.time


def reset() -> None:
    global _version
    with _lock:
        _entries.clear()
        _version += 1


def _prune(now: float) -> None:
    global _version
    dead = [k for k, (_, _, exp) in _entries.items() if exp <= now]
    for k in dead:
        del _entries[k]
    if dead:
        _version += 1


def version() -> int:
    with _lock:
        _prune(_clock())
        return _version


def touch(project: str, kind: str, obj: str, section: str, *, user_id: int, name: str) -> float:
    """登记或续期，返回到期时刻（epoch 秒）。续期不算变化。"""
    global _version
    now = _clock()
    key = (project, kind, obj, section, user_id)
    with _lock:
        _prune(now)
        old = _entries.get(key)
        if old is None and len(_entries) >= MAX_ENTRIES:
            raise Full
        exp = now + TTL_SECONDS
        _entries[key] = (name, old[1] if old else now, exp)
        if old is None:
            _version += 1
        return exp


def release(project: str, kind: str, obj: str, section: str, *, user_id: int) -> bool:
    global _version
    with _lock:
        hit = _entries.pop((project, kind, obj, section, user_id), None) is not None
        if hit:
            _version += 1
        return hit


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


def listing(project: str, kind: str, obj: str, *, user_id: int) -> list[dict]:
    """该对象上正在编辑的人：段落、显示名、是否本人、开始与到期时间。"""
    with _lock:
        _prune(_clock())
        rows = [(k[3], v[0], k[4] == user_id, v[1], v[2]) for k, v in _entries.items()
                if k[0] == project and k[1] == kind and k[2] == obj]
    rows.sort(key=lambda r: (r[0], r[3], r[1]))
    return [{"section": s, "display_name": n, "mine": m, "since": _iso(a), "expires_at": _iso(e)}
            for s, n, m, a, e in rows]
