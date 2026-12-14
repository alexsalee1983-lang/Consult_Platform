"""五期 A21：签署锁定知识版本、更正版 / 增量版、基线交付包版本与依据清单。

- 签署锁定（依据清单）：签署记录（sign_offs.versions）钉住了签署时各章的版本号，章节版本只追加不改；
  B30 在每个版本里存了逐段来源（sources["blocks"]，含写入时依据的知识条目版本）。依据清单 = 最近一次签署
  钉住的各章版本里逐段引用的条目编号 + 版本 + 引用的章节和段落，由这两份不可变数据算出，签后不随知识库变化。
  不建表、不加迁移。B30 之前写入的版本没有存段落来源，版本号记 None（“版本未知”），变化按“签署后发布了新版本”判断。
- 依据变化：按知识库当前状态逐条核对锁定的依据——条目已下线 / 没有现行版本 → retired；现行版本标为已废止或
  已被替代（F3② register_signed_basis 同一事件）→ repealed；现行版本号大于锁定版本（B25 保鲜、B26 生命周期、
  B31 比对发布的新版）→ updated。
- 一键生成更正版 / 增量版草稿（start）：有 retired / repealed 的是“更正版”，只有 updated 的是“增量版”。
  已签署交付件重开（签署记录追加一条 action=correct，原签署记录和已签版本留存只读，同 A26 客户意见重开），
  只改受影响段落：在这些段落末尾加“【待更正：…】”标记、其余段落逐字不变（B30 据此沿用来源），受影响的章标“需更新”。
  之后走原签署门禁：标记没删、章没改写前门禁不放行（quality.gate），改完重新评审、提交、签署，签署版本号加 1。
- 专家只审增量（increment）：与最近一次签署钉住的版本比，只列改过的章和其中新出现的段落（含 B30 来源标签）。
- 基线交付包（BASELINE_PROJECTS，默认 SOC-BASE、IRE-BASE 两个虚拟项目，各一包）：包版本 = 各交付件签署版本号的最大值，
  依据清单按条目合并；依据发布新版或废止时（kb.review.publish 挂钩）自动对受影响的已签署交付件出增量版 / 更正版，
  以项目经理名义写入，审计 trigger=basis-change。客户项目不自动重开，只登记质量事件（F3②），由项目经理一键生成。
审计只记交付件编号、条目编号、版本号、章节号和段落数，不记正文。
"""
from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..kb import refs as kb_refs
from ..models import Deliverable, Project, SignOff, User
from ..models.kb import KbVersion
from . import cards, deliverables, provenance

SIGN, CORRECT = "sign", "correct"
CORRECTION, INCREMENT = "correction", "increment"
KIND_NAMES = {CORRECTION: "更正版", INCREMENT: "增量版"}
RETIRED, REPEALED, UPDATED = "retired", "repealed", "updated"
CHANGE_NAMES = {RETIRED: "已下线", REPEALED: "已废止或被替代", UPDATED: "已发布新版本"}
MARK = "【待更正"
STALE = "依据变更待复核"
TRIGGER_AUTO = "basis-change"


class CorrectionError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _utc(t: datetime | None) -> datetime | None:
    if t is None:
        return None
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


def baseline_codes() -> set[str]:
    return {c.strip().upper() for c in (get_settings().baseline_projects or "").split(",") if c.strip()}


def is_baseline(project: Project) -> bool:
    return project.code.upper() in baseline_codes()


def _flow(db: Session, d: Deliverable) -> list[SignOff]:
    return list(db.scalars(select(SignOff).where(SignOff.deliverable_id == d.id, SignOff.action.in_((SIGN, CORRECT)))
                           .order_by(SignOff.id)))


def last_sign(db: Session, d: Deliverable) -> SignOff | None:
    return next((s for s in reversed(_flow(db, d)) if s.action == SIGN), None)


def signed_version(db: Session, d: Deliverable) -> int:
    """签署版本号：第几次签署（首签 v1，每出一版更正版 / 增量版并签署加 1）。"""
    return int(db.scalar(select(func.count(SignOff.id)).where(SignOff.deliverable_id == d.id,
                                                              SignOff.action == SIGN)) or 0)


def _locked(db: Session, d: Deliverable) -> tuple[dict, datetime | None]:
    s = last_sign(db, d)
    if s is not None:
        return dict(s.versions or {}), _utc(s.created_at)
    if d.status == "signed":                 # 没有签署记录的旧数据：按当前版本
        return {str(x.seq): x.current_version for x in d.sections}, _utc(d.updated_at)
    return {}, None


def locked_basis(db: Session, d: Deliverable) -> list[dict]:
    """依据清单：[{ref, doc_id, version, sections: [{section, blocks: [段落下标]}]}]，按条目编号、版本排序。"""
    versions, _ = _locked(db, d)
    acc: dict[tuple[str, int | None], dict] = {}
    for s in d.sections:
        ver = int(versions.get(str(s.seq), 0) or 0)
        v = deliverables.get_version(s, ver) if ver else None
        if v is None:
            continue
        for b in provenance.blocks_of(v):
            for k in b.get("kb", []):
                if k.get("found") is False:
                    continue
                key = (k.get("doc_id") or k.get("ref", ""), k.get("version"))
                e = acc.setdefault(key, {"ref": k.get("ref", key[0]), "doc_id": key[0], "version": key[1],
                                         "sections": defaultdict(list)})
                if b["i"] not in e["sections"][s.seq]:
                    e["sections"][s.seq].append(b["i"])
    out = []
    for key in sorted(acc, key=lambda k: (k[0], k[1] or 0)):
        e = acc[key]
        out.append({**e, "sections": [{"section": seq, "blocks": bl} for seq, bl in sorted(e["sections"].items())]})
    return out


def changes(db: Session, d: Deliverable, basis: list[dict] | None = None) -> list[dict]:
    """锁定的依据里，知识库现在已有变化的（每条带 change 和现行版本号）。"""
    basis = locked_basis(db, d) if basis is None else basis
    if not basis:
        return []
    _, at = _locked(db, d)
    resolved = kb_refs.resolve(db, {e["ref"] for e in basis})
    vids = {r.current_version_id for r in resolved.values() if r.current_version_id is not None}
    rows = {i: (n, st, pub) for i, n, st, pub in db.execute(
        select(KbVersion.id, KbVersion.version, KbVersion.ref_status, KbVersion.published_at)
        .where(KbVersion.id.in_(vids))).all()} if vids else {}
    out = []
    for e in basis:
        r = resolved.get(e["ref"])
        n, st, pub = rows.get(r.current_version_id, (None, "", None)) if r is not None else (None, "", None)
        if r is None or not r.usable:
            change = RETIRED
        elif st in ("repealed", "superseded"):
            change = REPEALED
        elif e["version"] is not None and n is not None and n > e["version"]:
            change = UPDATED
        elif e["version"] is None and at is not None and (pu := _utc(pub)) is not None and pu > at:
            change = UPDATED
        else:
            continue
        out.append({**e, "change": change, "change_name": CHANGE_NAMES[change], "current_version": n})
    return out


def pending(db: Session, d: Deliverable) -> dict | None:
    """进行中的更正版 / 增量版：最近一条流程记录是 correct 且还没再签。"""
    flow = _flow(db, d)
    if not flow or flow[-1].action != CORRECT or d.status == "signed":
        return None
    s = flow[-1]
    kind = next((k for k, name in KIND_NAMES.items() if (s.comment or "").startswith(name)), CORRECTION)
    return {"kind": kind, "name": KIND_NAMES[kind], "version": signed_version(db, d) + 1,
            "since": s.created_at, "actor": s.actor}


def _note(c: dict) -> str:
    ver = f" v{c['version']}" if c.get("version") else ""
    tail = f"，现行 v{c['current_version']}，请核对" if c["change"] == UPDATED and c.get("current_version") else ""
    return f"所引依据 {c['doc_id']}{ver} {c['change_name']}{tail}"


def start(db: Session, user: User, project: Project, d: Deliverable, *, trigger: str = "manual") -> dict:
    """一键生成更正版 / 增量版草稿：只改受影响段落，之后走原签署门禁。"""
    action = "deliverable.correction"
    db.refresh(d, with_for_update=True)
    if d.status != "signed":
        raise CorrectionError(409, f"{d.code} 不是已签署状态，没有可更正的签署版本")
    if project.tier == "strict" and cards.active_consent(db, project) is None:
        raise CorrectionError(422, "严格保护项目没有有效的客户书面同意，平台不收交付件内容")
    found = changes(db, d)
    if not found:
        raise CorrectionError(409, f"{d.code} 签署锁定的依据都没有变化，不需要更正")
    kind = CORRECTION if any(c["change"] != UPDATED for c in found) else INCREMENT
    affected: dict[int, dict[int, list[str]]] = defaultdict(lambda: defaultdict(list))
    for c in found:
        for sec in c["sections"]:
            for i in sec["blocks"]:
                affected[sec["section"]][i].append(_note(c))
    n = signed_version(db, d)
    versions, _ = _locked(db, d)
    listed = "、".join(dict.fromkeys(f"{c['doc_id']} {c['change_name']}" for c in found))
    db.add(SignOff(project_id=project.id, deliverable_id=d.id, action=CORRECT, revision=d.revision,
                   versions={str(s.seq): s.current_version for s in d.sections}, actor=user.username,
                   comment=f"{KIND_NAMES[kind]} v{n + 1}：{listed}"[:2000]))
    d.status = "drafting"
    db.flush()
    blocks = 0
    for seq, marks in sorted(affected.items()):
        s = deliverables.require_section(d, seq)
        v = deliverables.get_version(s, int(versions.get(str(seq), 0) or 0) or None)
        if v is None:
            continue
        texts = provenance.split_blocks(v.body)
        for i, notes in marks.items():
            if i < len(texts):
                texts[i] = f"{texts[i]}\n{MARK}：{'；'.join(dict.fromkeys(notes))}。请按现行依据改写本段后删去本标记】"
                blocks += 1
        deliverables.write_section(db, user, project, d, seq, "\n\n".join(texts),
                                   note=f"{KIND_NAMES[kind]} v{n + 1}：只改受影响段落")
        s.stale_reason = f"{KIND_NAMES[kind]}：{STALE}"
    sections = sorted(affected)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, kind=kind, signed_version=n, draft_version=n + 1, sections=sections,
                 blocks=blocks, refs=sorted({c["doc_id"] for c in found}), trigger=trigger)
    db.commit()
    return {"kind": kind, "name": KIND_NAMES[kind], "version": n + 1, "sections": sections, "blocks": blocks}


def marked_sections(d: Deliverable) -> list[int]:
    """当前正文里还留着“待更正”标记的章（签署门禁用）。"""
    return [s.seq for s in d.sections if (v := deliverables.get_version(s)) is not None and MARK in v.body]


def increment(db: Session, d: Deliverable) -> list[dict]:
    """与最近一次签署钉住的版本比：只列改过的章和新出现的段落（专家只审增量）。没签过的返回空。"""
    versions, at = _locked(db, d)
    if at is None and not versions:
        return []
    out = []
    for s in d.sections:
        cur = deliverables.get_version(s)
        ver = int(versions.get(str(s.seq), 0) or 0)
        if cur is None or cur.version == ver:
            continue
        old = deliverables.get_version(s, ver) if ver else None
        old_sha = {b["sha"] for b in provenance.blocks_of(old)} if old is not None else set()
        cur_blocks = provenance.for_review(cur)
        cur_sha = {b["sha"] for b in cur_blocks}
        out.append({"section": s.seq, "title": s.title, "from_version": ver or None, "to_version": cur.version,
                    "changed": [{"i": b["i"], "text": b["text"], "labels": b["labels"]}
                                for b in cur_blocks if b["sha"] not in old_sha],
                    "removed": len(old_sha - cur_sha)})
    return out


def state(db: Session, project: Project, d: Deliverable) -> dict:
    basis = locked_basis(db, d)
    s = last_sign(db, d)
    return {"deliverable": d.code, "status": d.status, "baseline": is_baseline(project),
            "signed_version": signed_version(db, d), "signed_at": s.created_at if s else None,
            "signed_by": s.actor if s else "", "basis": basis,
            "changes": changes(db, d, basis) if d.status == "signed" else [],
            "pending": pending(db, d), "increment": increment(db, d) if d.status != "signed" else []}


def package(db: Session, project: Project) -> dict:
    """基线交付包：包版本（各交付件签署版本号的最大值）+ 合并的依据清单 + 各交付件状态。"""
    rows, merged = [], {}
    for d in sorted(project.deliverables, key=lambda x: x.code):
        basis = locked_basis(db, d)
        ch = changes(db, d, basis) if d.status == "signed" else []
        p = pending(db, d)
        rows.append({"code": d.code, "title": d.title, "status": d.status, "signed_version": signed_version(db, d),
                     "basis": len(basis), "changes": len(ch), "pending": p["name"] if p else ""})
        for e in basis:
            m = merged.setdefault((e["doc_id"], e["version"]), {"doc_id": e["doc_id"], "version": e["version"],
                                                                "deliverables": []})
            m["deliverables"].append(d.code)
    return {"project": project.code, "baseline": is_baseline(project),
            "version": max((r["signed_version"] for r in rows), default=0), "deliverables": rows,
            "basis": [merged[k] for k in sorted(merged, key=lambda k: (k[0], k[1] or 0))]}


def on_kb_published(db: Session) -> list[tuple[str, str]]:
    """知识条目发布新版本或废止后：基线包里依据有变化的已签署交付件自动出增量版 / 更正版（以项目经理名义）。
    失败只记审计，不影响知识发布。"""
    from .loops import managers

    codes = baseline_codes()
    if not codes:
        return []
    projects = db.scalars(select(Project).where(func.upper(Project.code).in_(codes),
                                                Project.deleted_at.is_(None))).all()
    done: list[tuple[str, str]] = []
    for p in projects:
        for d in [x for x in p.deliverables if x.status == "signed"]:
            if not changes(db, d):
                continue
            name = next(iter(managers(db, p)), None)
            u = db.scalar(select(User).where(User.username == name)) if name else None
            if u is None:
                audit.record(db, actor="platform", action="deliverable.correction", result="blocked",
                             project_code=p.code, deliverable=d.code, reason="no_manager", trigger=TRIGGER_AUTO)
                db.commit()
                continue
            try:
                start(db, u, p, d, trigger=TRIGGER_AUTO)
                done.append((p.code, d.code))
            except (CorrectionError, deliverables.DeliverableError) as e:
                db.rollback()
                audit.record(db, actor="platform", action="deliverable.correction", result="blocked",
                             project_code=p.code, deliverable=d.code, reason=f"error_{e.status}", trigger=TRIGGER_AUTO)
                db.commit()
    return done
