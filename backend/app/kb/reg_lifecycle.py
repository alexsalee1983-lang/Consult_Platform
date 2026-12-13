"""三期 B26：法规生命周期跟踪——python -m app.cli kb-reg-lifecycle [--date YYYY-MM-DD] [--dry-run]，worker 每日执行。

依据（L4 条目现行版本）记施行日 effective_date、废止日 repeal_date、替代关系：ref_replaces（本文件替代的旧文件）、
ref_replaced_by（被谁替代）、ref_amends（本文件部分修订的文件）。按日期自动切换现行状态：

- 即将实施且施行日已到 → 现行；
- 废止日已到 → 已废止（写了替代文件的为已被替代）；
- 本文件为现行且写了 ref_replaces：被替代的旧文件（名称或文号对上的依据，现行或即将实施）→ 已被替代，替代文件记本文件；
- 写了 ref_amends 的：被部分修订的文件不改状态，只进受影响清单，由知识专家复核相关条款；
- 同一文件新版本（五期 B31，与季度人工清单对账补的漏项）：名称相同或标准号去掉年份后相同、版本不同的现行依据，
  按标准号或版本里的年份先后，较新的现行时旧的 → 已被替代，替代文件记新的；没有年份或同年多版本、先后判断
  不了的进受影响清单（versions），由知识专家复核（施行日发布时没写会取发布日，不拿来排先后）。

切换沿用 B5 的做法（basis_change.publish_status）：沿用现行版本建新版本、平台核对后直接发布、旧版本保留
（自动化优先原则，二期开发计划第十二节）。发布后 B4 照旧提醒引用它的交付件复核，B9 照旧在评审和签署时拦下已废止、
已被替代的引用；已签署的交付件不改动，只在受影响清单里计数提示。条目有未完成的草稿或待审版本时不动，转人工。

受影响清单（每份状态变化或被部分修订的依据一行）：正文或依据字段写了该文件名称或文号的其他知识条目编号；
引用该依据条目的交付件计数（在办 / 已签署 / 章节数，不返回项目代号，知识侧看不到项目区）。
可重复执行：状态已对的不再改。不联网、不调模型。审计只记计数和条目编号，不记文件名称。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import KbItem, KbVersion
from . import basis_change as bc
from . import meta

PLATFORM_REVIEWER = "platform:reg-lifecycle"
AMENDED, CHANGED, VERSIONS = "amended", "changed", "versions"
KIND_NAMES = {CHANGED: "状态变化", AMENDED: "被部分修订", VERSIONS: "多版本并存，先后判断不了"}
_MIN_NAME = 4                     # 名称或文号太短时不按正文包含判断，免得误报
_YEAR_TAIL = re.compile(r"[-—–](\d{4})$")
_YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")


@dataclass
class Change:
    doc_id: str
    old: str
    new: str
    reason: str
    applied: bool = False
    version: int | None = None
    skipped: str = ""


@dataclass
class Affected:
    doc_id: str
    kind: str                      # changed 状态变了 / amended 被部分修订 / versions 多版本并存
    items: list[str] = field(default_factory=list)
    deliverables: dict = field(default_factory=dict)


@dataclass
class Report:
    day: date
    applied: bool
    changes: list[Change] = field(default_factory=list)
    affected: list[Affected] = field(default_factory=list)

    def counts(self) -> dict:
        return {"changes": len(self.changes), "applied": sum(c.applied for c in self.changes),
                "skipped": sum(bool(c.skipped) for c in self.changes), "affected": len(self.affected),
                "items": sum(len(a.items) for a in self.affected),
                "open_deliverables": sum(a.deliverables.get("open", 0) for a in self.affected)}


def due_status(v: KbVersion, today: date) -> str | None:
    """按日期该有的现行状态；不需要改时返回 None。"""
    if v.ref_status in ("repealed", "superseded"):
        return None
    if v.repeal_date and v.repeal_date <= today:
        return "superseded" if v.ref_replaced_by else "repealed"
    if v.ref_status == "upcoming" and v.effective_date and v.effective_date <= today:
        return "current"
    return None


def _n(s: str) -> str:
    return bc.norm(unicodedata.normalize("NFKC", s or ""))


def _names(v: KbVersion) -> set[str]:
    return {x for x in (_n(v.ref_document), _n(v.ref_code)) if len(x) >= _MIN_NAME}


def _deliverable_refs(db: Session) -> list[tuple[int, str, dict]]:
    """各交付件章节当前版本的来源标注：(交付件 id, 交付件状态, sources)。"""
    from ..models import Deliverable, DeliverableSection, SectionVersion

    return [tuple(r) for r in db.execute(
        select(Deliverable.id, Deliverable.status, SectionVersion.sources)
        .join(DeliverableSection, DeliverableSection.deliverable_id == Deliverable.id)
        .join(SectionVersion, (SectionVersion.section_id == DeliverableSection.id)
              & (SectionVersion.version == DeliverableSection.current_version))).all()]


def deliverable_counts(refs: list[tuple[int, str, dict]], doc_id: str) -> dict:
    """引用 doc_id 的交付件：在办（未签署）、已签署（只提示）和章节数。"""
    hits = [(d, st) for d, st, src in refs
            if any(isinstance(x, dict) and x.get("found") and x.get("ref") == doc_id
                   for x in (src or {}).get("knowledge", []))]
    return {"open": len({d for d, st in hits if st != "signed"}), "signed": len({d for d, st in hits if st == "signed"}),
            "sections": len(hits)}


def doc_key(v: KbVersion) -> str:
    """同一文件不同版本的键：有标准号或文号按它（去掉末尾年份），否则按文件名称。"""
    code = _n(v.ref_code)
    if len(code) >= _MIN_NAME:
        return "C:" + _YEAR_TAIL.sub("", code)
    doc = _n(v.ref_document)
    return "D:" + doc if len(doc) >= _MIN_NAME else ""


def _year(v: KbVersion) -> int | None:
    """标准号末尾年份，没有时取版本字段里的年份。"""
    m = _YEAR_TAIL.search(_n(v.ref_code)) or _YEAR.search(_n(v.ref_version))
    return int(m.group(1)) if m else None


def version_tag(v: KbVersion) -> str:
    """区分版本：有年份按年份（“2019”与“2019版”算同一版），否则按版本字段（“未注明”、空返回空串）。"""
    y = _year(v)
    if y:
        return str(y)
    return "" if (v.ref_version or "").strip() in ("", "未注明") else _n(v.ref_version)


def _same_doc_versions(basis: list[tuple[KbItem, KbVersion]], plan: dict[int, tuple[str, str, str]]
                       ) -> tuple[dict[int, tuple[str, str, str]], set[int]]:
    """同一文件多个版本都现行：较新的现行时旧的已被替代；先后判断不了的返回第二项。"""
    groups: dict[str, list[tuple[KbItem, KbVersion]]] = {}
    for i, v in basis:
        status = plan.get(i.id, (v.ref_status,))[0]
        k = doc_key(v)
        if k and status in ("current", "upcoming") and version_tag(v):
            groups.setdefault(k, []).append((i, v))
    out: dict[int, tuple[str, str, str]] = {}
    unsure: set[int] = set()
    for pairs in groups.values():
        tags = {version_tag(v) for _, v in pairs}
        if len(tags) < 2:
            continue
        status = {i.id: plan.get(i.id, (v.ref_status,))[0] for i, v in pairs}
        if not all(_year(v) for _, v in pairs):
            unsure |= {i.id for i, _ in pairs}
            continue
        key = {i.id: _year(v) for i, v in pairs}
        cur = [(i, v) for i, v in pairs if status[i.id] == "current"]
        if not cur:
            continue
        latest = max(key[i.id] for i, _ in cur)
        top = [(i, v) for i, v in cur if key[i.id] == latest]
        ni, nv = min(top, key=lambda p: p[0].doc_id)
        by = f"{nv.ref_document} {nv.ref_code or nv.ref_version}".strip()
        for i, v in pairs:
            if key[i.id] < latest and version_tag(v) != version_tag(nv):
                out[i.id] = ("superseded", by, f"同一文件新版本：{i.doc_id} 由 {ni.doc_id} 替代")
    return out, unsure


def _plan(basis: list[tuple[KbItem, KbVersion]], today: date
          ) -> tuple[dict[int, tuple[str, str, str]], set[int], dict[int, str]]:
    """{item.id: (新状态, 替代文件, 原因)}、被部分修订的条目 id、{条目 id: versions / undated}（转人工复核）。"""
    plan: dict[int, tuple[str, str, str]] = {}
    for i, v in basis:
        ns = due_status(v, today)
        if ns:
            why = "废止日已到" if ns in ("repealed", "superseded") else "施行日已到"
            plan[i.id] = (ns, v.ref_replaced_by, why)
    amended: set[int] = set()
    for i, v in basis:
        status = plan.get(i.id, (v.ref_status,))[0]
        if status != "current":
            continue
        for target, is_replace in ((v.ref_replaces, True), (v.ref_amends, False)):
            t = _n(target)
            if len(t) < _MIN_NAME:
                continue
            by = f"{v.ref_document} {v.ref_version}".strip()
            for j, w in basis:
                if j.id == i.id or t not in {_n(w.ref_document), _n(w.ref_code)}:
                    continue
                if _n(w.ref_document) == _n(v.ref_document) and w.ref_version == v.ref_version:
                    continue                                  # 同一文件同一版本的其他条款
                if not is_replace:
                    amended.add(j.id)
                elif plan.get(j.id, (w.ref_status,))[0] in ("current", "upcoming"):
                    plan[j.id] = ("superseded", by, f"被替代：{j.doc_id} 由 {i.doc_id} 替代")
    same, unsure = _same_doc_versions(basis, plan)
    for k, x in same.items():
        plan.setdefault(k, x)
    review = {k: VERSIONS for k in unsure if k not in plan}
    return plan, amended, review


def _citing_items(db: Session, v: KbVersion, self_id: int) -> list[str]:
    names = _names(v)
    if not names:
        return []
    rows = db.execute(select(KbItem.id, KbItem.doc_id, KbVersion.body, KbVersion.ref_document, KbVersion.ref_code)
                      .join(KbVersion, KbVersion.id == KbItem.current_version_id)
                      .where(KbItem.retired.is_(False), KbVersion.status == "published")
                      .order_by(KbItem.doc_id)).all()
    out = []
    for iid, doc_id, body, doc, code in rows:
        if iid == self_id or _names_eq(names, doc, code):
            continue
        text = _n(body) + "|" + _n(doc) + "|" + _n(code)
        if any(n in text for n in names):
            out.append(doc_id)
    return out


def _names_eq(names: set[str], doc: str, code: str) -> bool:
    """同一份文件的其他条款不算“引用它的条目”。"""
    return bool(names & {_n(doc), _n(code)}) and _n(doc) in names


def run(db: Session, today: date, *, apply: bool = True, actor: str = "platform",
        only: set[str] | None = None) -> Report:
    """only：只处理这些条目编号（排查用）；替代关系仍按全库匹配。"""
    basis = bc._basis_versions(db)
    by_id = {i.id: (i, v) for i, v in basis}
    open_drafts = set(db.scalars(select(KbVersion.item_id).where(KbVersion.status.in_(("draft", "in_review")))))
    plan, amended, review = _plan(basis, today)
    if only is not None:
        plan = {k: x for k, x in plan.items() if by_id[k][0].doc_id in only}
        amended = {k for k in amended if by_id[k][0].doc_id in only}
        review = {k: x for k, x in review.items() if by_id[k][0].doc_id in only}
    report = Report(day=today, applied=apply)
    refs: list[tuple[int, str, dict]] | None = None
    off: list[dict] = []                   # 六期 B59：当天切成已废止 / 已被替代的，排降级与自动复审
    for iid in sorted(plan, key=lambda k: by_id[k][0].doc_id):
        item, v = by_id[iid]
        ns, replaced_by, why = plan[iid]
        c = Change(doc_id=item.doc_id, old=v.ref_status, new=ns, reason=why)
        report.changes.append(c)
        if iid in open_drafts:
            c.skipped = "条目有未完成的草稿或待审版本，请处理后再登记"
        elif apply:
            note = f"法规生命周期（{today.isoformat()}）：{why}，现行状态改为{meta.REF_STATUSES[ns]}"
            eff = v.effective_date or today if ns == "current" else None
            nv = bc.publish_status(db, PLATFORM_REVIEWER, item, status=ns, replaced_by=replaced_by,
                                   effective=eff, note=note, reviewer=PLATFORM_REVIEWER)
            c.applied, c.version = True, nv.version
            off.append({"doc_id": item.doc_id, "status": ns, "replaced_by": replaced_by})
    for iid in sorted(set(plan) | amended | set(review), key=lambda k: by_id[k][0].doc_id):
        item, v = by_id[iid]
        if refs is None:
            refs = _deliverable_refs(db)
        kind = CHANGED if iid in plan else AMENDED if iid in amended else review[iid]
        report.affected.append(Affected(doc_id=item.doc_id, kind=kind,
                                        items=_citing_items(db, v, iid),
                                        deliverables=deliverable_counts(refs, item.doc_id)))
    if off:
        from . import basis_downgrade
        basis_downgrade.enqueue(db, off, today, actor=actor)
    if report.changes or report.affected:
        audit.record(db, actor=actor, action="kb.reg_lifecycle", result="allowed", day=today.isoformat(),
                     applied=apply, counts=report.counts(), rule="reg-lifecycle",
                     doc_ids=[c.doc_id for c in report.changes][:200],
                     amended=[a.doc_id for a in report.affected if a.kind == AMENDED][:200],
                     review=[a.doc_id for a in report.affected if a.kind == VERSIONS][:200])
    return report


def format_report(r: Report) -> str:
    lines = [f"法规生命周期 {r.day.isoformat()}（{'已登记' if r.applied else '只比对'}）"]
    for c in r.changes:
        st = f"v{c.version}" if c.applied else (c.skipped or "未登记")
        lines.append(f"  {c.doc_id}  {meta.REF_STATUSES.get(c.old, c.old or '未注明')} → "
                     f"{meta.REF_STATUSES[c.new]}  {c.reason}  [{st}]")
    for a in r.affected:
        d = a.deliverables
        lines.append(f"  受影响 {a.doc_id}（{KIND_NAMES[a.kind]}）：引用条目 "
                     f"{'、'.join(a.items) or '无'}；交付件在办 {d.get('open', 0)}、已签署 {d.get('signed', 0)}"
                     f"（只提示）、章节 {d.get('sections', 0)}")
    if len(lines) == 1:
        lines.append("  无到期变化")
    return "\n".join(lines)


SOURCES = {PLATFORM_REVIEWER: "lifecycle", bc.PLATFORM_REVIEWER: "basis-check"}


def changes_since(db: Session, since: datetime) -> list[dict]:
    """依据变更结果（五期 B31，供 A21 基线包增量版、更正版使用）：since 之后发布的 L4 新版本里，现行状态、
    替代文件或版本与上一版不同的，按发布时间排。每项：doc_id、version、old_status、new_status、replaced_by、
    old_ref_version、ref_version、at、source（lifecycle 到日切换 / basis-check 清单登记 / review 人工审核后发布）。
    只返回编号和元数据，不含正文。"""
    from ..models import KbReview

    rows = db.execute(select(KbItem, KbVersion).join(KbVersion, KbVersion.item_id == KbItem.id)
                      .where(KbItem.layer == "L4", KbVersion.published_at.is_not(None),
                             KbVersion.published_at >= since, KbVersion.version > 1)
                      .order_by(KbVersion.published_at, KbVersion.id)).tuples().all()
    out: list[dict] = []
    for item, v in rows:
        prev = db.scalar(select(KbVersion).where(KbVersion.item_id == item.id, KbVersion.version < v.version,
                                                 KbVersion.published_at.is_not(None))
                         .order_by(KbVersion.version.desc()).limit(1))
        if prev is None or (prev.ref_status, prev.ref_replaced_by, prev.ref_version) == \
                (v.ref_status, v.ref_replaced_by, v.ref_version):
            continue
        reviewers = set(db.scalars(select(KbReview.reviewer).where(KbReview.version_id == v.id)))
        source = next((SOURCES[r] for r in sorted(reviewers) if r in SOURCES), "review")
        out.append({"doc_id": item.doc_id, "version": v.version, "old_status": prev.ref_status,
                    "new_status": v.ref_status, "replaced_by": v.ref_replaced_by,
                    "old_ref_version": prev.ref_version, "ref_version": v.ref_version,
                    "at": v.published_at.isoformat(), "source": source})
    return out
