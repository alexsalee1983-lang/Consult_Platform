"""条目引用次数与 180 天归档候选（六期 B80，X23；docs/知识健康口径v3.4.md、docs/知识中心规划定稿.md 第十一节）。

- 引用次数与最后引用日：复用 B29 引用统计口径（app/kb/feedback.py）——Agent 写入章节里核对得上的引用（按章节去重）
  加对话回复附的参考知识（按回复计）；这里不限窗口，累计到今天，旧编号别名算到现行编号上。
- 归档候选：已发布、未下线、未归档、建条满 ARCHIVE_DAYS 天，且近 ARCHIVE_DAYS 天零引用。只列候选，不判红绿。
- 批确认：知识管理员按批确认归档；只收当前仍是候选的条目，其他的跳过并说明原因。归档只挂状态标签
  （kb_item_labels kind=status，app/kb/labels.py），退出检索默认结果，不删除、不改版本、不影响审计；可恢复。
- 投料箱“被引用 N 次”：投料产生的条目（版本 upload_id）的引用次数合计；“已发布”= 投料产生的条目已有现行版本（#1129）。
- 只出编号、标题和计数；审计 kb.archive 只记条目编号和个数。
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import aware, utcnow
from ..core.permissions import KNOWLEDGE_ADMIN, roles_of
from ..models import KbItem, KbVersion, Message, User
from ..models.deliverable import SectionVersion
from . import labels
from . import refs as kb_refs
from ..core.errors import ServiceError

ARCHIVE_DAYS = 180


class ArchiveError(ServiceError, ValueError):
    pass


@dataclass
class Cite:
    count: int = 0
    last: datetime | None = None
    times: list[datetime] = field(default_factory=list)   # #2005：每次引用的时间（知识全景近 30 天有效引用）

    def hit(self, at: datetime | None) -> None:
        self.count += 1
        at = aware(at)
        if at is not None:
            self.times.append(at)
            if self.last is None or at > self.last:
                self.last = at


def citations(db: Session) -> dict[str, Cite]:
    """现行编号 → 累计引用次数与最后引用日。章节按 (条目, 章节) 去重，最后引用日取最近一次 Agent 写入该章节的时间。"""
    rows = list(db.execute(select(SectionVersion.section_id, SectionVersion.sources, SectionVersion.created_at)
                           .where(SectionVersion.agent_code != "")).tuples())
    raw = {k["ref"] for _, src, _ in rows for k in (src or {}).get("knowledge", []) if k.get("found") and k.get("ref")}
    canon = kb_refs.canonical(db, raw) if raw else {}
    last_in_section: dict[tuple[str, int], datetime | None] = {}
    for section_id, src, at in rows:
        for k in (src or {}).get("knowledge", []):
            if k.get("found") and k.get("ref"):
                key = (str(canon.get(k["ref"]) or k["ref"]), section_id)
                prev, at_ = last_in_section.get(key), aware(at)
                if key not in last_in_section or (at_ is not None and (prev is None or at_ > prev)):
                    last_in_section[key] = at_
    out: dict[str, Cite] = defaultdict(Cite)
    for (doc_id, _), at in last_in_section.items():
        out[doc_id].hit(at)
    for refs, at in db.execute(select(Message.kb_refs, Message.created_at).where(Message.role == "assistant")).tuples():
        for d in {r.get("doc_id", "") for r in (refs or []) if isinstance(r, dict) and r.get("doc_id")}:
            out[d].hit(at)
    return dict(out)


def _live(db: Session) -> list[tuple[KbItem, KbVersion]]:
    return list(db.execute(select(KbItem, KbVersion).join(KbVersion, KbVersion.id == KbItem.current_version_id)
                           .where(KbItem.retired.is_(False), KbVersion.status == "published")).tuples())


def _row(item: KbItem, v: KbVersion, c: Cite | None) -> dict[str, Any]:
    return {"doc_id": item.doc_id, "title": v.title, "layer": item.layer, "citations": c.count if c else 0,
            "last_cited": c.last.isoformat() if c and c.last else None}


def candidates(db: Session, now: datetime | None = None, days: int = ARCHIVE_DAYS,
               cites: dict[str, Cite] | None = None) -> list[dict[str, Any]]:
    """归档候选：建条满 days 天、近 days 天零引用、仍在用且未归档的条目，按最后引用日（从没被引用的在前）、编号排序。"""
    cutoff = (now or utcnow()) - timedelta(days=days)
    cites = citations(db) if cites is None else cites
    archived = labels.archived_ids(db)
    out = []
    for item, v in _live(db):
        c = cites.get(item.doc_id)
        created = aware(item.created_at)
        if item.id in archived or (created is not None and created > cutoff):
            continue
        if c is None or c.last is None or c.last < cutoff:
            out.append(_row(item, v, c))
    out.sort(key=lambda x: (x["last_cited"] or "", x["doc_id"]))
    return out


def _require_admin(db: Session, user: User) -> None:
    if KNOWLEDGE_ADMIN not in roles_of(db, user.id):
        raise ArchiveError(403, "归档只由知识管理员确认")


def confirm(db: Session, user: User, doc_ids: list[str], now: datetime | None = None) -> dict[str, Any]:
    """知识管理员按批确认归档。只归当前仍是候选的条目；其他的进 skipped（不是候选 / 已归档）。"""
    _require_admin(db, user)
    wanted = list(dict.fromkeys(d.strip() for d in doc_ids if d and d.strip()))
    if not wanted:
        raise ArchiveError(422, "请至少选一条归档候选")
    ok = {c["doc_id"] for c in candidates(db, now)}
    items = {i.doc_id: i for i in db.scalars(select(KbItem).where(KbItem.doc_id.in_(wanted)))}
    archived = labels.archived_ids(db)
    done, skipped = [], []
    for d in wanted:
        item = items.get(d)
        if item is not None and item.id in archived:
            skipped.append({"doc_id": d, "reason": "已归档"})
        elif item is None or d not in ok:
            skipped.append({"doc_id": d, "reason": "不是归档候选"})
        else:
            labels.set_archived(db, item.id, True)
            done.append(d)
    db.commit()
    if done:
        audit.record(db, actor=user.username, action="kb.archive", result="allowed", doc_ids=done, count=len(done),
                     ids_sha=audit.digest(",".join(sorted(done))))     # 6.10：条目编号清单哈希
    return {"archived": done, "skipped": skipped}


def restore(db: Session, user: User, doc_id: str) -> dict[str, Any]:
    """恢复：摘掉归档状态，重新进检索默认结果。"""
    _require_admin(db, user)
    item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
    if item is None or not labels.set_archived(db, item.id, False):
        raise ArchiveError(404, "没有这条已归档的条目")
    db.commit()
    audit.record(db, actor=user.username, action="kb.archive_restore", result="allowed", doc_ids=[doc_id], count=1)
    return {"doc_id": doc_id, "archived": False}


def archived(db: Session) -> list[dict[str, Any]]:
    ids = labels.archived_ids(db)
    if not ids:
        return []
    cites = citations(db)
    rows = db.execute(select(KbItem, KbVersion).outerjoin(KbVersion, KbVersion.id == KbItem.current_version_id)
                      .where(KbItem.id.in_(ids)).order_by(KbItem.doc_id)).tuples()
    return [_row(i, v, cites.get(i.doc_id)) for i, v in rows if v is not None]


_SLACK = timedelta(days=1)                         # SQL 先按放宽一天的界粗筛（各库时间存法不一），再在 Python 里按原口径精确判


def _cited_since(db: Session, cutoff: datetime) -> set[str]:
    """近 cutoff 起有过引用的现行编号（口径同 citations：章节引用按 canonical 归到现行编号，对话按 kb_refs 的 doc_id）。
    #1403：只读窗口内的章节版本与助手消息，不全表计数。"""
    lo = cutoff - _SLACK
    rows = [(src, at) for src, at in db.execute(
        select(SectionVersion.sources, SectionVersion.created_at)
        .where(SectionVersion.agent_code != "", SectionVersion.created_at >= lo)).tuples()
        if (a := aware(at)) is not None and a >= cutoff]
    raw = {k["ref"] for src, _ in rows for k in (src or {}).get("knowledge", []) if k.get("found") and k.get("ref")}
    canon = kb_refs.canonical(db, raw) if raw else {}
    out = {str(canon.get(r) or r) for r in raw}
    for refs, at in db.execute(select(Message.kb_refs, Message.created_at)
                               .where(Message.role == "assistant", Message.created_at >= lo)).tuples():
        if (a := aware(at)) is not None and a >= cutoff:
            out |= {r.get("doc_id", "") for r in (refs or []) if isinstance(r, dict) and r.get("doc_id")}
    return out


def candidate_count(db: Session, now: datetime | None = None, days: int = ARCHIVE_DAYS) -> int:
    """归档候选数（与 candidates 同口径）。#1403：我的任务、指标看板只要数量——只取编号与建条时间，
    SQL 层先排掉建条不满 days 天的，引用只看窗口内的，不读正文、不实例化条目。"""
    cutoff = (now or utcnow()) - timedelta(days=days)
    archived = labels.archived_ids(db)
    live = db.execute(select(KbItem.id, KbItem.doc_id, KbItem.created_at)
                      .join(KbVersion, KbVersion.id == KbItem.current_version_id)
                      .where(KbItem.retired.is_(False), KbVersion.status == "published",
                             or_(KbItem.created_at.is_(None), KbItem.created_at <= cutoff + _SLACK))).tuples()
    old = [(i, d) for i, d, at in live if i not in archived and ((a := aware(at)) is None or a <= cutoff)]
    if not old:
        return 0
    cited = _cited_since(db, cutoff)
    return sum(1 for _, d in old if d not in cited)


def summary(db: Session, now: datetime | None = None) -> dict[str, int]:
    """知识健康与指标看板用：归档候选数、已归档数（不判红绿）。"""
    return {"candidates": candidate_count(db, now), "archived": len(labels.archived_ids(db)), "days": ARCHIVE_DAYS}


def cited_by_upload(db: Session, upload_ids: list[int]) -> dict[int, int]:
    """投料 → 它产生的条目（任一版本 upload_id 指向它）累计被引用次数。"""
    if not upload_ids:
        return {}
    pairs = set(db.execute(select(KbVersion.upload_id, KbItem.doc_id).join(KbItem, KbItem.id == KbVersion.item_id)
                           .where(KbVersion.upload_id.in_(upload_ids))).tuples())
    if not pairs:
        return {}
    cites = citations(db)
    out: dict[int, int] = defaultdict(int)
    for up, d in pairs:
        if up is not None:
            out[up] += cites[d].count if d in cites else 0
    return dict(out)


def published_uploads(db: Session, upload_ids: list[int]) -> set[int]:
    """#1129：投料 → 它产生的条目里至少一条已有现行（已发布）版本。"""
    if not upload_ids:
        return set()
    rows = db.scalars(select(KbVersion.upload_id).join(KbItem, KbItem.id == KbVersion.item_id)
                      .where(KbVersion.upload_id.in_(upload_ids), KbItem.current_version_id.is_not(None)))
    return {u for u in rows if u is not None}


def upload_outcome(db: Session, upload_id: int) -> dict[str, int]:
    """#1879（总成 5.10 走查 A6）：收尾复盘“沉淀去向：已发布 N · 退回 N · 被引用 N”，与投料箱“我投的”同源——
    已发布同 published_uploads（条目已有现行版本）、被引用同 cited_by_upload、退回同投料去标识退回（deid_rejected），
    这里按这份投料产生的条目计数：退回 = 条目没有现行版本且来自这份投料的版本都被退回；整份投料去标识退回记 1。只出数。"""
    from ..models import KbUpload

    up = db.get(KbUpload, upload_id)
    if up is None:
        return {"published": 0, "returned": 0, "cited": 0}
    items: dict[str, tuple[bool, set[str]]] = {}
    for doc_id, cur, status in db.execute(
            select(KbItem.doc_id, KbItem.current_version_id, KbVersion.status)
            .join(KbItem, KbItem.id == KbVersion.item_id).where(KbVersion.upload_id == upload_id)).tuples():
        live, sts = items.get(doc_id, (False, set()))
        items[doc_id] = (live or cur is not None, sts | {status})
    published = sum(1 for live, _ in items.values() if live)
    returned = sum(1 for live, sts in items.values() if not live and sts == {"rejected"})
    if up.status == "deid_rejected" and not items:
        returned += 1
    return {"published": published, "returned": returned,
            "cited": cited_by_upload(db, [upload_id]).get(upload_id, 0)}
