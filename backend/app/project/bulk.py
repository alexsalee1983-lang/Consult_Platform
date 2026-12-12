"""单 1250：列表接口逐项目算健康卡时，按表一次取齐各项目的行（免 N+1，同 configs.prefetch 的做法）。

with bulk.scope(db, project_ids): 期间 rows(db, 键, 项目号, 取数函数) 第一次遇到某键时用 取数函数(全部项目号)
一次取齐（返回 {项目号: [行]}），之后按项目号直接给；不在范围内（单项目页面）返回 None，调用方照旧逐项目查。
只用于只读汇总，范围结束即清空，不跨请求缓存。
"""
from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import Any

from sqlalchemy.orm import Session

_KEY = "bulk_rows"


@contextmanager
def scope(db: Session, project_ids: list[int]) -> Generator[None]:
    db.info[_KEY] = {"ids": set(project_ids), "rows": {}}
    try:
        yield
    finally:
        db.info.pop(_KEY, None)


def rows(db: Session, key: str, project_id: int, load: Callable[[list[int]], dict[int, list[Any]]]) -> list[Any] | None:
    st = db.info.get(_KEY)
    if not st or project_id not in st["ids"]:
        return None
    if key not in st["rows"]:
        st["rows"][key] = load(sorted(st["ids"]))
    return st["rows"][key].get(project_id, [])


def shared(db: Session, key: str, make: Callable[[], Any]) -> Any:
    """与项目无关、同一范围内可复用的对象（如知识对账引擎）；不在范围内每次现做。"""
    st = db.info.get(_KEY)
    if not st:
        return make()
    if key not in st["rows"]:
        st["rows"][key] = make()
    return st["rows"][key]


def group(items: Any, pid: Callable[[Any], int]) -> dict[int, list[Any]]:
    out: dict[int, list[Any]] = {}
    for x in items:
        out.setdefault(pid(x), []).append(x)
    return out
