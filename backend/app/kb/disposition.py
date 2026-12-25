"""知识在审逐条定去向（六期 #2186，负责人 2026-12-25 拍板）。

每个在审版本（含非 SRC）只算一个去向，五种之一：
  auto_publish 自动发布（照常抽检）/ agent_fill Agent 补全 / refetch 重采 / reject 驳回 / manual 人工卡。
不变式：各去向条数之和 == 在审总数，“无去向” == 0（tests/test_kb_disposition.py）。

本模块只判去向、出理由（人工卡上写 Agent 已做什么、卡在哪），不改库；执行动作（重采包、驳回、排补全）
由后续工作项接到每小时任务上，取代 ingest 逐批次重扫与 db 分段回扫。审计、日志不记原文，只记条数。
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..models import KbReview, KbVersion
from ..services import guard
from . import agent_review, autopublish, source_fill

AUTO, AGENT, REFETCH, REJECT, MANUAL = "auto_publish", "agent_fill", "refetch", "reject", "manual"
KINDS = (AUTO, AGENT, REFETCH, REJECT, MANUAL)
LABELS = {AUTO: "自动发布（照常抽检）", AGENT: "Agent 补全", REFETCH: "重采", REJECT: "驳回", MANUAL: "人工卡"}

# 原件找不到（拍板 3：自动发采集机重采一次，再失败下线）
REFETCH_STUCK = ("no_file", "missing", "no_manifest")


@dataclasses.dataclass(frozen=True)
class Disposition:
    kind: str
    why: str                     # 人工卡上写：Agent 已做什么、卡在哪；不含原文


def _fill(rows: list[dict | None]) -> dict:
    """最近一条补全记录的 source_fill 段（没有为空）。"""
    for f in reversed(rows):
        sf = (f or {}).get("source_fill")
        if sf:
            return dict(sf)
    return {}


def classify(v: KbVersion, fill_rows: list[dict | None], reviewers: Iterable[str]) -> Disposition:
    """一个在审版本的去向。fill_rows：该版本 agent_fill 记录的 findings（按 id 升序）；reviewers：全部审核人。"""
    g = guard.check("\n".join((v.title or "", v.summary or "", v.body or "")))
    if g.blocked:
        return Disposition(REJECT, "现行机密级检测仍命中（两档都不收，拍板 2）")
    human = any(not r.startswith(autopublish.AUTO_REVIEWERS) for r in reviewers)
    if v.candidate_result == "returned" or v.item.retired or human:
        return Disposition(MANUAL, "抽检退回、已有人工意见或条目已下线，留人工定")
    sf = _fill(fill_rows)
    stuck = list(sf.get("stuck") or [])
    if not sf:
        if v.item.doc_type == "SRC":
            return Disposition(AGENT, "还没有补全记录，排 Agent 依据原文补全")
        if not (v.ref_document or "").strip():
            return Disposition(MANUAL, "依据为空（#2055），Agent 无从补全，请人补依据或驳回")
        if (agent_review.eligible(v) or agent_review.advisory(v)) and not any(
                r == agent_review.REVIEWER for r in reviewers):
            return Disposition(AGENT, "排知识审核 Agent 审核")
        return Disposition(MANUAL, "Agent 已审过或不适用 Agent，等知识专家审核")
    if not stuck:
        return Disposition(AUTO, "依据原文核验已全过，照常抽检发布")
    done = "；".join(str(x) for x in (sf.get("done") or [])) or "补全未完成"
    where = "、".join(source_fill.STUCK.get(k, k) for k in stuck)
    if any(k in REFETCH_STUCK for k in stuck):
        return Disposition(REFETCH, f"原件找不到（{where}），发采集机重采一次，再失败下线")
    if source_fill.temporary({"source_fill": sf}):
        if source_fill._attempt({"source_fill": sf}) <= source_fill.FILL_RETRY:
            return Disposition(AGENT, f"临时卡点（{where}），恢复后重排补全")
        return Disposition(MANUAL, f"Agent 已做：{done}；临时卡点重排 {source_fill.FILL_RETRY} 次仍卡在：{where}")
    if "confidential" in stuck:
        return Disposition(AGENT, "补全时机密级卡点，现行检测未命中，放回补全（拍板 2）")
    if "code" in stuck and source_fill._stale_code({"source_fill": sf}):
        return Disposition(AGENT, "旧口径文号卡点，按 B87 无文号口径重排补全")
    return Disposition(MANUAL, f"Agent 已做：{done}；卡在：{where}")


def disposition_all(db: Session) -> dict[int, Disposition]:
    """全部在审版本 → 去向（批量查补全记录与审核人，不逐条查库）。"""
    fills: dict[int, list[dict | None]] = defaultdict(list)
    who: dict[int, list[str]] = defaultdict(list)
    for vid, role, reviewer, f in db.execute(
            select(KbReview.version_id, KbReview.review_role, KbReview.reviewer, KbReview.findings)
            .join(KbVersion, KbVersion.id == KbReview.version_id)
            .where(KbVersion.status == "in_review").order_by(KbReview.id)):
        who[vid].append(reviewer or "")
        if role == source_fill.ROLE:
            fills[vid].append(f)
    out: dict[int, Disposition] = {}
    for v in db.scalars(select(KbVersion).options(selectinload(KbVersion.item))
                        .where(KbVersion.status == "in_review").order_by(KbVersion.id)):
        out[v.id] = classify(v, fills.get(v.id, []), who.get(v.id, []))
    return out


def summary(db: Session) -> dict[str, int | dict[str, int]]:
    """按去向报条数；none 恒为 0（不变式），total 为在审总数。"""
    got = disposition_all(db)
    counts = {k: 0 for k in KINDS}
    for d in got.values():
        counts[d.kind] += 1
    total = int(db.scalar(select(func.count()).select_from(KbVersion).where(KbVersion.status == "in_review")) or 0)
    return {"total": total, "none": total - sum(counts.values()), "by_kind": counts}
