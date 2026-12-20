"""六期 A198（#1442）：单一推送通道的变更来源（平台原生 SSE，不加依赖）。

每个进程一个轮询器（只在有连接时运行）：每 push_poll_seconds 查一次“变更快照”，与上一次比出变了的名字，扇出给本进程的全部连接。
快照只有四样，都是小查询：
- 表版本号（A195 task_table_versions：业务会话提交后按改动的表加 1，跨进程、跨 worker 都写这一张表）；
- 后台任务的最新编号与最近开始、结束时刻（jobs 不记版本号；待办表自己的刷新任务不算，免得自己触发自己）；
- 待办表最近一次重算时刻（worker 刷新待办后，各连接按需重算本人未读数）；
- 正在编辑在线状态的版本号（#1859，本进程内存，不查库）。
多进程（G11）下各进程各查各的库，以库为准，不需要进程间转发；推送内容只有表名，不带对象编号和原文，
页面收到后照常经各自接口取数（权限仍由接口把关）。
"""
from __future__ import annotations

import asyncio
import logging
import weakref

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import SessionLocal
from ..models import Job, TaskItem

log = logging.getLogger(__name__)

JOBS = "jobs"
TASKS = "task_items"
INTERNAL = "ext:"


def snapshot(db: Session) -> dict[str, object]:
    from ..project import presence, task_store

    snap: dict[str, object] = dict(task_store.versions(db))
    snap[presence.TABLE] = presence.version()   # #1859 正在编辑：本进程内存，变化即推 presence
    row = db.execute(select(func.max(Job.id), func.max(Job.started_at), func.max(Job.finished_at))
                     .where(Job.kind != task_store.REFRESH_JOB)).one()
    snap[JOBS] = tuple(str(x) for x in row)
    snap[TASKS] = str(db.scalar(select(func.max(TaskItem.computed_at))))
    return snap


def diff(old: dict[str, object], new: dict[str, object]) -> set[str]:
    """变了的名字（新增、删除、值不同）；内部依赖名（ext:）不外露。"""
    return {k for k in old.keys() | new.keys() if old.get(k) != new.get(k) and not k.startswith(INTERNAL)}


def _read() -> dict[str, object] | None:
    try:
        with SessionLocal() as db:
            return snapshot(db)
    except Exception as e:  # noqa: BLE001  库短暂不可用：本轮不推，下一轮再比
        log.warning("推送变更快照读取失败：%s", type(e).__name__)
        return None


class Hub:
    """一个事件循环一个（生产每进程一个循环）。"""

    def __init__(self) -> None:
        self.subs: set[asyncio.Queue[set[str]]] = set()
        self.task: asyncio.Task | None = None

    def subscribe(self) -> asyncio.Queue[set[str]]:
        q: asyncio.Queue[set[str]] = asyncio.Queue()
        self.subs.add(q)
        if self.task is None or self.task.done():
            self.task = asyncio.get_running_loop().create_task(self._run())
        return q

    def unsubscribe(self, q: asyncio.Queue[set[str]]) -> None:
        self.subs.discard(q)

    async def _run(self) -> None:
        last: dict[str, object] | None = None
        while self.subs:
            cur = await asyncio.to_thread(_read)
            if cur is not None:
                changed = diff(last, cur) if last is not None else set()
                for q in list(self.subs) if changed else ():
                    q.put_nowait(changed)
                last = cur
            await asyncio.sleep(get_settings().push_poll_seconds)


_hubs: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Hub] = weakref.WeakKeyDictionary()


def hub() -> Hub:
    loop = asyncio.get_running_loop()
    h = _hubs.get(loop)
    if h is None:
        h = _hubs[loop] = Hub()
    return h
