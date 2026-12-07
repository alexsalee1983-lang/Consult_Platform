"""六期 B72 防刷绿·认可类抽检（docs/知识中心开发计划v3.3.md 第四节：“认可类任务按比例抽检，扩展现有‘修改率接近 0’提醒”）。

- 每天随知识健康快照跑一次（worker._health_snapshot）。
- 按人看近 WINDOW_DAYS 天的内容审核“采纳”：采纳数 >= EDIT_MIN_REVIEWS 且改过稿的占比 <= EDIT_LOW_RATE
  （长期几乎不改、可能在顺手点采纳），就从此人采纳且没改过、仍是现行版本的条目里按 SAMPLE_RATE 抽（至少 1 条），
  标 sample_state=pending 进抽检队列（与自动发布共用，知识专家抽检；采纳人本人不能抽检，见 autopublish.sample_check）。
- 可重复执行：已抽过的（pending / passed / failed）计入目标数，不重复抽；抽哪几条按版本号哈希定序，结果稳定。
- 审计 kb.approval_sample 只记人名、采纳数、改稿数、新抽条数，不记正文；不调模型、不建表、不加迁移。
"""
from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import KbItem, KbReview, KbVersion

EDIT_MIN_REVIEWS = 20       # 有修改记录的采纳至少这么多条才判断，免得样本太少误报
EDIT_LOW_RATE = 0.05        # 修改率不高于 5% 算“接近 0”

WINDOW_DAYS = 30
SAMPLE_RATE = 0.1          # 被判“几乎不改”的人，近期采纳按 10% 抽检
MACHINES = ("platform", "agent", "kb-reviewer")
SAMPLED = ("pending", "passed", "failed")


def _order(version_id: int) -> str:
    return hashlib.sha256(f"approval-sample:{version_id}".encode()).hexdigest()


def run(db: Session, now: datetime | None = None) -> list[dict[str, Any]]:
    """按人判断并补抽；返回每个被判“几乎不改”的人的 {reviewer, approved, edited, target, added}。"""
    now = now or utcnow()
    rows = db.execute(
        select(KbReview.reviewer, KbReview.findings, KbVersion, KbItem.current_version_id, KbItem.retired)
        .join(KbVersion, KbReview.version_id == KbVersion.id).join(KbItem, KbVersion.item_id == KbItem.id)
        .where(KbReview.review_role == "content", KbReview.decision == "approve",
               KbReview.reviewer.not_in(MACHINES), KbReview.created_at >= now - timedelta(days=WINDOW_DAYS))).all()
    by: dict[str, list[tuple[bool, KbVersion, bool]]] = defaultdict(list)
    for reviewer, findings, v, current_id, retired in rows:
        edited = bool((findings or {}).get("edited")) if isinstance(findings, dict) else False
        live = current_id == v.id and not retired and v.status == "published"
        by[reviewer].append((edited, v, live))
    out = []
    for reviewer in sorted(by):
        items = by[reviewer]
        n, edited = len(items), sum(e for e, _, _ in items)
        if n < EDIT_MIN_REVIEWS or edited / n > EDIT_LOW_RATE:
            continue
        pool = [v for e, v, live in items if not e and live]
        target = min(len(pool), max(1, math.ceil(n * SAMPLE_RATE)))
        have = sum(v.sample_state in SAMPLED for v in pool)
        fresh = sorted((v for v in pool if v.sample_state not in SAMPLED), key=lambda v: _order(v.id))
        added = fresh[:max(0, target - have)]
        for v in added:
            v.sample_state = "pending"
        if added:
            db.commit()
            audit.record(db, actor="platform", action="kb.approval_sample", result="allowed", reviewer=reviewer,
                         approved=n, edited=edited, added=len(added))
        out.append({"reviewer": reviewer, "approved": n, "edited": edited, "target": target, "added": len(added)})
    return out


def approvers(v: KbVersion) -> set[str]:
    """人工内容审核采纳过这个版本的人（认可类抽检不能由采纳人自己抽）。"""
    return {r.reviewer for r in v.reviews if r.review_role == "content" and r.decision == "approve"
            and r.reviewer not in MACHINES}
