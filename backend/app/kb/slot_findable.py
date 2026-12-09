"""六期 B79（X22）：槽位“找不到”检测（docs/知识健康口径v3.4.md 第三节第 3 条，docs/知识中心规划定稿.md 第十一节）。

库里有该槽位挂载的条目、但用槽位检索词检索时前 5 条里一条都没有 → 写稿时等于没有，对账判勉强、原因“找不到”。
- 每天随知识健康快照跑一次（reconcile.snapshot_data），结果（槽位键列表）存进快照 notfound；对账引擎读最近一份快照。
- 只走全文检索（与写稿同样按条目类型、产品含通用过滤，只看已发布现行版本），不调模型（不做向量、不重排）、不写审计。
- 库里没有挂载条目的槽位原因本来就是“没有”，不算找不到；只存槽位键，不存检索词以外的正文。
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

TOP = 5
KEY = "notfound"

SearchFn = Callable[[str, str, str], list[int]]


def top_items(db: Session, query: str, product: str, doc_type: str, k: int = TOP) -> list[int]:
    """槽位检索词的全文检索前 k 条条目编号（同一条目只算一次）。"""
    from ..core.db import KB_BIND
    from ..models import KbChunk, KbVersion
    from . import search

    query = query.strip()
    if not query:
        return []
    where, params = search._filters("", product, "", doc_type, True)
    postgres = db.get_bind(KbChunk).dialect.name == "postgresql"
    ranked = (search._fulltext_pg if postgres else search._fulltext_simple)(db, query, where, params)
    if not ranked:
        return []
    ids = [cid for cid, _ in ranked]
    rows = db.execute(select(KbChunk.id, KbVersion.item_id).join(KbVersion, KbVersion.id == KbChunk.version_id)
                      .where(KbChunk.id.in_(ids)), bind_arguments=KB_BIND).all()
    item_of: dict[int, int] = {int(r[0]): int(r[1]) for r in rows}
    out: list[int] = []
    for cid in ids:
        i = item_of.get(cid)
        if i is not None and i not in out:
            out.append(i)
            if len(out) >= k:
                break
    return out


def scan(demands: dict[str, Any], supply: Iterable[Any], find: SearchFn) -> list[str]:
    """逐个新格式槽位：有挂载条目、前 5 条无一命中 → 找不到。返回槽位键（reconcile.slot_key）。"""
    from . import meta
    from .reconcile import slot_key

    supply = list(supply)
    out: set[str] = set()
    for prod, d in demands.items():
        for slots in d.chapters.values():
            for s in slots:
                q = str(s.get("query") or "")
                types = (s["type"],) if s.get("type") else meta.KNOWLEDGE_LAYERS[s["layer"]]
                mounted = {x.id for x in supply if x.doc_type in types and x.covers(s["checkpoint"])}
                if not q or not mounted:
                    continue
                if not any(set(find(q, prod, t)) & mounted for t in types):
                    out.add(slot_key(prod, s["id"]))
    return sorted(out)


def run(db: Session, eng: Any) -> list[str]:
    """用对账引擎已读好的需求与供给跑一次检测。"""
    return scan(eng.demands, eng.supply, lambda q, p, t: top_items(db, q, p, t))


def latest(db: Session) -> frozenset[str]:
    """最近一份快照里的找不到槽位键（没有快照或早先快照没存时为空）。"""
    from ..models.kb import KbHealthSnapshot
    from .health_snapshot import V33

    cells = db.scalar(select(KbHealthSnapshot.cells).order_by(KbHealthSnapshot.snap_date.desc()).limit(1))
    v = (cells or {}).get(V33) or {}
    return frozenset(map(str, v.get(KEY) or ()))


def mark(row: dict[str, Any]) -> dict[str, Any]:
    """把一个槽位对账结果标成找不到：可用降勉强，原因加“找不到”；已是缺的不变（缺比勉强差）。"""
    if row["state"] == "missing":
        return row
    row["state"] = "weak"
    row["reasons"] = sorted({*row.get("reasons", []), KEY})
    row["notfound"] = True
    return row
