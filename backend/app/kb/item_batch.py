"""六期 #1704（v10 走查后续，演示 v10 KC.list 批量条 batch()）：知识管理员在知识全景条目列表批量确认、退回、归档、转派。
不加表、不加迁移、不调模型。

- **确认**：对所选条目的待审版本逐条走单条审核（review.review，知识管理员 = 合规审核通过），规则不放宽；不需要合规审核的跳过并给原因。
- **退回**：所选待审版本退回（status → rejected，与单条退回一致，作者另建新版本），必填一句理由；理由作为审核意见留给作者，
  先过机密级检测；审计只记长度与摘要哈希。
- **归档**：走已有的按批归档（cite_archive.confirm），只归 180 天零引用的候选。
- **转派**：所选待审版本改派一位在用的知识专家或知识管理员（kb_review_assignments，score=0 记人工转派，定时派单不收回）；
  不派给版本作者。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..core.errors import ServiceError
from ..models import KbItem, KbReview, KbReviewAssignment, KbVersion, User
from ..services import guard
from . import cite_archive, gap_ops
from . import review as rv

ACTIONS = ("confirm", "return", "archive", "reassign")
LIMIT = 200
MANUAL = 0                       # kb_review_assignments.score=0：知识管理员人工转派


class ItemBatchError(ServiceError):
    pass


def _pending(db: Session, doc_ids: list[str]) -> dict[str, KbVersion]:
    rows = db.scalars(select(KbVersion).join(KbItem, KbItem.id == KbVersion.item_id)
                      .where(KbItem.doc_id.in_(doc_ids), KbVersion.status == "in_review"))
    return {v.item.doc_id: v for v in rows}


def batch(db: Session, user: User, doc_ids: list[str], action: str, *, to: str = "", reason: str = "") -> dict[str, Any]:
    wanted = list(dict.fromkeys(d.strip() for d in doc_ids if d and d.strip()))
    if not wanted or len(wanted) > LIMIT:
        raise ItemBatchError(400, f"一次选 1～{LIMIT} 条")
    if action not in ACTIONS:
        raise ItemBatchError(400, "只支持批量确认、退回、归档、转派")
    reason = reason.strip()
    target = None
    if action == "return":
        if not reason:
            raise ItemBatchError(400, "退回要写一句理由")
        if guard.check(reason).blocked:
            raise ItemBatchError(400, "理由含机密级内容（口令、密钥、漏洞细节、拓扑、个人信息等），不收")
    elif action == "reassign":
        try:
            target = gap_ops._reviewers(db, to)
        except gap_ops.GapOpsError as e:
            raise ItemBatchError(e.status, str(e)) from e

    if action == "archive":
        try:
            r = cite_archive.confirm(db, user, wanted)
        except cite_archive.ArchiveError as e:
            raise ItemBatchError(e.status, str(e)) from e
        done, skipped = r["archived"], r["skipped"]
    else:
        pend = _pending(db, wanted)
        done, skipped = [], []
        now = utcnow()
        for d in wanted:
            v = pend.get(d)
            if v is None:
                skipped.append({"doc_id": d, "reason": "没有待审版本"})
                continue
            if action == "confirm":
                try:
                    rv.review(db, user, v, "compliance", "approve")
                except rv.ReviewError as e:
                    db.rollback()
                    skipped.append({"doc_id": d, "reason": str(e)})
                    continue
            elif action == "return":
                mine = next((r for r in v.reviews if r.reviewer == user.username and r.review_role == "compliance"), None)
                if mine is None:                     # 唯一约束（版本、审核人、角色）：本人先通过过的改成退回
                    db.add(KbReview(version_id=v.id, reviewer=user.username, review_role="compliance", decision="reject",
                                    comment=reason[:1000]))
                else:
                    mine.decision, mine.comment = "reject", reason[:1000]
                v.status = "rejected"
                db.query(KbReviewAssignment).filter(KbReviewAssignment.version_id == v.id).delete()
            else:
                assert target is not None
                if target.username in rv._authors(v):
                    skipped.append({"doc_id": d, "reason": "不能派给版本作者"})
                    continue
                a = db.scalar(select(KbReviewAssignment).where(KbReviewAssignment.version_id == v.id))
                if a is None:
                    db.add(KbReviewAssignment(version_id=v.id, assignee=target.username, score=MANUAL, assigned_at=now))
                else:
                    a.assignee, a.score, a.assigned_at = target.username, MANUAL, now
                v.remind_stage = 0
            done.append(d)
        db.commit()
    audit.record(db, actor=user.username, action="kb.item_batch", result="allowed", op=action, doc_ids=done,
                 n=len(done), skipped=len(skipped), to=target.username if target else "",
                 reason_len=len(reason), reason_hash=audit.digest(reason) if reason else "")
    return {"done": done, "skipped": skipped}
