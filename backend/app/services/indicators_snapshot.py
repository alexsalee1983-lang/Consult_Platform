"""#2396（总成 2.7 / 6.0 第 7 条）：指标看板 /api/indicators 读快照，不在每次读取时现算。

- 快照：按时间窗天数各存一份算好的看板数字（进程内），连同计算时读到的各表及其写入版本号。
- 写入时更新的计数：复用“我的任务”待办表的表版本号（app/project/task_store.py，迁移 0102）——业务会话提交后
  按改动的表加 1；本模块不新建表、不新增迁移。
- 命中：北京日期与设置指纹没变（task_store.stamp）、未超兜底时长、依赖表版本都没变，就只查一次表版本号，
  另加一条按主键取 jobs / llm_usage 最大编号（这两张表写得太频繁，不进表版本号），不扫明细表。
- 过期即按原口径现算（app/services/indicators.py 等，口径不变），算完写回快照。
- 只存数字和口径（与接口返回相同），不含项目代号和正文；进程重启即丢，下次读时重算。
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..models import Job, LlmUsage
from ..project import task_store

SNAPSHOT_TTL = 600.0   # 秒；兜底时长（job 状态变化等不进版本号的改动最多晚这么久）。单测里 conftest 置 0 关掉
_memo: dict[int, tuple[str, dict[str, int], tuple[Any, ...], datetime, dict]] = {}


def _live(db: Session) -> tuple[Any, ...]:
    """不进表版本号、但看板读到的两张表：按主键取最大编号（一条 SQL，走主键索引）。"""
    return tuple(db.execute(select(select(func.max(Job.id)).scalar_subquery(),
                                   select(func.max(LlmUsage.id)).scalar_subquery())).one())


def get(db: Session, days: int, build: Callable[[], dict]) -> dict:
    if SNAPSHOT_TTL <= 0:
        return build()
    st, now = task_store.stamp(), utcnow()
    cur, live = task_store.versions(db), _live(db)    # 先取版本再算：算的过程中有写入，下次读时照样过期
    hit = _memo.get(days)
    if (hit and hit[0] == st and hit[2] == live and now - hit[3] < timedelta(seconds=SNAPSHOT_TTL)
            and all(cur.get(t, 0) == v for t, v in hit[1].items())):
        return hit[4]
    with task_store.capture() as seen:
        out = build()
    _memo[days] = (st, {t: cur.get(t, 0) for t in task_store._deps(seen)}, live, now, out)
    return out


def clear() -> None:
    _memo.clear()
