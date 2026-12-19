"""二期 B4：发布影响——交付件引用的知识条目更新或下线后，提醒项目顾问复核。

依据：章节版本的 sources.knowledge（写入时核对过的 [L4-…] 等条目标注，见 app/project/deliverables.py）。
不新增表：读取时比较“条目现行版本的发布时间”与“章节当前版本的写入时间”——
- updated：条目在本章当前版本写入之后发布了新版本，建议复核；
- retired：条目已下线。
章节改写（新版本）后，提醒自然消失。

隔离：项目侧接口只给项目成员（非成员 404），列出本项目哪些章节引用了哪些条目；知识侧接口只返回计数
（引用它的项目数、交付件数、章节数），不返回项目代号和交付件内容（知识侧看不到项目区）。
知识区与主库是两个库：分开查询，在内存里比对，不 JOIN。
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Deliverable, DeliverableSection, Project, SectionVersion
from ..kb import refs as kb_refs
from ..models.kb import KbItem, KbVersion

UPDATED, RETIRED, BASIS = "updated", "retired", "basis"
BASIS_OFF = ("repealed", "superseded")       # 六期 B67：依据换版（B5/B26 发布的已废止、已被替代）


def _utc(t: datetime | None) -> datetime | None:
    if t is None:
        return None
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


def cited_doc_ids(v: SectionVersion | None) -> list[str]:
    """本版本里核对上的知识条目编号（去重，保持顺序）。"""
    if v is None:
        return []
    refs = (v.sources or {}).get("knowledge", [])
    return list(dict.fromkeys(x["ref"] for x in refs if isinstance(x, dict) and x.get("found") and x.get("ref")))


def _kb_state(db: Session, doc_ids: set[str]
              ) -> dict[str, tuple[str, bool, int | None, datetime | None, datetime | None, str, dict]]:
    """引用编号（现行编号或别名，B15）→ (现行编号, 已下线, 现行版本号, 现行版本发布时间, 依据已变降级时间, 降级原因,
    本条已换版的旧 → 新条款)。第 5、6 项（六期 B59；#1586 加原因）：现行版本因依据换版 / 废止标了待复查时为标记时间与原因，
    否则为空；第 7 项（#1695）：现行版本本身已废止 / 已被替代（B5/B26 或条目关系“取代”发布）时的勘误卡条款，否则为空。"""
    if not doc_ids:
        return {}
    resolved = kb_refs.resolve(db, doc_ids)
    vids = {r.current_version_id for r in resolved.values() if r.current_version_id is not None}
    from ..kb import basis_downgrade

    vers = {v.id: (v.version, v.published_at, *((v.recheck_at, v.recheck_reason or "") if basis_downgrade.flagged(v)
                                                 else (None, "")), _own_clause(v))
            for v in db.scalars(select(KbVersion).where(KbVersion.id.in_(vids)))} if vids else {}
    out = {}
    for ref, r in resolved.items():
        n, p, f, why, own = vers.get(r.current_version_id, (None, None, None, "", {}))
        out[ref] = (r.doc_id, r.retired, n, _utc(p), _utc(f), why, own)
    return out


def _clause(v: KbVersion, doc_id: str) -> dict:
    """#1586 勘误卡：旧条款（文号或文件名 + 版本，都没有时用条目编号）→ 新条款（替代文件 / 无替代）。"""
    return {"old": " ".join(x for x in ((v.ref_code or v.ref_document), v.ref_version) if x).strip() or doc_id,
            "new": v.ref_replaced_by or ("无替代" if v.ref_status == "repealed" else "")}


def _own_clause(v: KbVersion) -> dict:
    return _clause(v, v.item.doc_id) if v.ref_status in BASIS_OFF else {}


def _clause_from_reason(why: str) -> dict:
    """#1586（总成 6.7 勘误卡）：降级原因“依据已变：编号 状态，新版 X / 无替代，请按新版复审”→ 旧条款、新条款。"""
    from ..kb.basis_downgrade import REASON
    if not why.startswith(REASON):
        return {}
    head, _, rest = why[len(REASON):].partition("，")
    new = rest.removesuffix("，请按新版复审").removeprefix("新版 ").strip()
    return {"old": head.strip(), "new": new} if head.strip() else {}


def _changes(v: SectionVersion, state: dict) -> list[dict]:
    out = []
    written = _utc(v.created_at)
    for ref in cited_doc_ids(v):
        if ref not in state:
            continue
        doc_id, retired, version, published, flagged, why, own = (*state[ref], "", {})[:7]   # doc_id 是现行编号，ref 是正文里写的；后两项可缺
        if retired:
            out.append({"doc_id": doc_id, "ref": ref, "change": RETIRED, "current_version": version})
        elif own and published is not None and written is not None and published > written:
            # #1695（总成 6.7）：所引条目本身在本章写入后被取代 / 废止（B5/B26 或条目关系“取代”），走勘误而非普通更新
            out.append({"doc_id": doc_id, "ref": ref, "change": BASIS, "current_version": version,
                        "control_ids": [], "basis_changed": True, **own})
        elif published is not None and written is not None and published > written:
            out.append({"doc_id": doc_id, "ref": ref, "change": UPDATED, "current_version": version})
        elif flagged is not None and written is not None and flagged > written:   # 六期 B59：所引条目的依据已变
            out.append({"doc_id": doc_id, "ref": ref, "change": BASIS, "current_version": version,
                        "control_ids": [], "basis_changed": True, **_clause_from_reason(why)})
    return out


def section_controls(v: SectionVersion | None) -> list[str]:
    """六期 B67：本版本挂的控制项（写入时由引用条目带出，见 deliverables.parse_sources）。"""
    return list((v.sources or {}).get("controls", [])) if v is not None else []


def _basis_changes(db: Session, controls: set[str]) -> list[tuple[str, set[str], int, datetime | None, dict]]:
    """挂这些控制项、现行状态为已废止或已被替代的依据（L4）：[(编号, 交集控制项, 现行版本号, 发布时间)]。
    控制项存 JSON 列，各库写法不一，取 L4 未下线条目在内存里求交集。"""
    if not controls:
        return []
    out = []
    for doc_id, cids, v in db.execute(
            select(KbItem.doc_id, KbItem.control_ids, KbVersion)
            .join(KbVersion, KbVersion.id == KbItem.current_version_id)
            .where(KbItem.layer == "L4", KbItem.retired.is_(False))).all():
        hit = set(cids or []) & controls
        if hit and v.ref_status in BASIS_OFF:    # #1586（总成 6.7）：带旧条款 → 新条款给勘误卡
            out.append((doc_id, hit, v.version, _utc(v.published_at), _clause(v, doc_id)))
    return out


def _basis_rows(v: SectionVersion, basis: list, cited: set[str]) -> list[dict]:
    """章节挂的控制项上有依据换版（且发布在本章当前版本之后、本章没直接引用它）→ 定位到本章。"""
    mine, written = set(section_controls(v)), _utc(v.created_at)
    return [{"doc_id": doc_id, "ref": doc_id, "change": BASIS, "current_version": num, "control_ids": sorted(hit & mine),
             **clause}
            for doc_id, hit, num, published, clause in basis
            if hit & mine and doc_id not in cited and published is not None and written is not None and published > written]


def control_sections(db: Session, project: Project, control_id: str) -> list[dict]:
    """六期 B67 反查：本项目哪些章节（当前版本）挂了该控制项。调用方先核项目成员（非成员 404）。"""
    ds = list(db.scalars(select(Deliverable).where(Deliverable.project_id == project.id).order_by(Deliverable.code)))
    cid = control_id.strip().upper()
    return [{"deliverable": d.code, "deliverable_title": d.title, "status": d.status, "section": s.seq,
             "section_title": s.title, "section_version": v.version}
            for d in ds for s, v in _current_versions(d) if cid in section_controls(v)]


def _current_versions(d: Deliverable) -> list[tuple[DeliverableSection, SectionVersion]]:
    out = []
    for s in d.sections:
        v = next((x for x in s.versions if x.version == s.current_version), None)
        if v is not None:
            out.append((s, v))
    return out


def deliverable_updates(db: Session, d: Deliverable) -> dict[int, list[dict]]:
    """交付件各章（seq → 变化列表），只含有变化的章。"""
    pairs = _current_versions(d)
    state = _kb_state(db, {x for _, v in pairs for x in cited_doc_ids(v)})
    out = {}
    basis = _basis_changes(db, {c for _, v in pairs for c in section_controls(v)})
    for s, v in pairs:
        ch = _changes(v, state)
        ch += _basis_rows(v, basis, {c["doc_id"] for c in ch} | set(cited_doc_ids(v)))
        if ch:
            out[s.seq] = ch
    return out


def project_updates(db: Session, project: Project) -> list[dict]:
    """本项目所有交付件里需要复核的引用（按交付件、章节排序）。"""
    ds = list(db.scalars(select(Deliverable).where(Deliverable.project_id == project.id).order_by(Deliverable.code)))
    pairs = [(d, s, v) for d in ds for s, v in _current_versions(d)]
    state = _kb_state(db, {x for _, _, v in pairs for x in cited_doc_ids(v)})
    basis = _basis_changes(db, {c for _, _, v in pairs for c in section_controls(v)})
    rows = []
    for d, s, v in pairs:
        ch_list = _changes(v, state)
        for ch in ch_list + _basis_rows(v, basis, {c["doc_id"] for c in ch_list} | set(cited_doc_ids(v))):
            rows.append({"deliverable": d.code, "deliverable_title": d.title, "status": d.status,
                         "section": s.seq, "section_title": s.title, "section_version": v.version, **ch})
    return rows


def citing_sections(db: Session, doc_id: str) -> list[tuple[int, int]]:
    """引用该条目的章节当前版本（按现行编号 + 全部别名匹配，B15）：[(项目 id, 交付件 id)]，每章一行。"""
    r = kb_refs.resolve(db, [doc_id]).get(doc_id)
    names = {doc_id} | ({r.doc_id, *kb_refs.aliases_of(db, r.item_id)} if r else set())
    rows = db.execute(select(Deliverable.project_id, Deliverable.id, SectionVersion.sources)
                      .join(DeliverableSection, DeliverableSection.deliverable_id == Deliverable.id)
                      .join(SectionVersion, (SectionVersion.section_id == DeliverableSection.id)
                            & (SectionVersion.version == DeliverableSection.current_version))).all()
    return [(p, d) for p, d, src in rows
            if any(isinstance(x, dict) and x.get("found") and x.get("ref") in names
                   for x in (src or {}).get("knowledge", []))]


def usage_counts(db: Session, doc_id: str) -> dict:
    """知识侧：引用该条目的章节当前版本计数。不返回项目代号和内容。"""
    hits = citing_sections(db, doc_id)
    return {"projects": len({p for p, _ in hits}), "deliverables": len({d for _, d in hits}), "sections": len(hits)}
