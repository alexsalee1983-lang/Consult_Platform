"""六期 A108：⑦ 资料与自评回收——客户资料唯一入口（docs/项目交付整体框架.md v0.3 ⑦，示意 36）。

第一段（本文件）：资料清单台账与批量拖入。
- 清单项：产品配置 inputs.materials（编号用配置 id，没有时按资料名派生 M-xxxxxxxx，与 A107 Excel 隐藏编号同一规则）；
  已签 D1 的“客户配合事项”资料清单是双方确认的，以它为准（利旧 A58 / A81 d2pack.d1_cooperation）。
- 状态只五种：未提供、已收未传、已入库、替代 / 不适用、被拦截退回（models/material.py）。
- 拖入多份：先查 A104 授权关口与严格档（整批拒绝），再逐份走 evidence.upload_document（机密级检测、对象存储、
  解析任务、去重全部利旧），按文件名里的隐藏编号、再按资料名挂清单项；被 guard 拦下的不保存文件，挂上的项记“被拦截退回”。
- 审计只记编号、数量与类别，不记文件名和原文（红线 4）。
"""
import hashlib
import re
import unicodedata
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import Evidence, MaterialReceipt, Project, User
from ..models.material import MATERIAL_STATUS
from ..services import guard
from . import evidence

MANUAL = ("missing", "offline", "substitute", "stored")   # 人工可改的状态；stored 须给已有的资料证据编号
_CODE = re.compile(r"M-[0-9A-Z]{2,8}", re.IGNORECASE)
_STRIP = re.compile(r"[\s\W_]+", re.UNICODE)


class MaterialError(ValueError):
    def __init__(self, status: int, detail: str | dict):
        super().__init__(detail if isinstance(detail, str) else "被拒绝")
        self.status = status
        self.detail = detail


@dataclass
class Item:
    code: str
    name: str
    provider: str
    required: bool


def material_code(name: str) -> str:
    """按资料名派生隐藏编号（与 A107 client_excel.material_code 同一规则；A107 合并后改为引用它）。"""
    return "M-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:8].upper()


def items(project: Project) -> list[Item]:
    from . import d2pack
    rows = [m for m in d2pack._product_inputs(project).get("materials") or [] if isinstance(m, dict) and m.get("name")]
    d1_names, _ = d2pack.d1_cooperation(project)
    if d1_names:                                  # 已签 D1 的资料清单为准；同名的沿用配置编号与提供方
        known = {str(m["name"]).strip(): m for m in rows}
        rows = [{**(known.get(n) or {}), "name": n, "required": True} for n in d1_names]
    out: list[Item] = []
    seen: set[str] = set()
    for m in rows:
        name = str(m.get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(Item(code=str(m.get("id") or material_code(name))[:32].upper(), name=name,
                        provider=str(m.get("provider") or "贵方接口人"), required=bool(m.get("required", True))))
    return out


def _norm(s: str) -> str:
    return _STRIP.sub("", unicodedata.normalize("NFKC", s)).lower()


def match(filename: str, its: list[Item]) -> Item | None:
    """先按文件名里的隐藏编号（M-01_xxx.docx），再按资料名（文件名包含资料名，或资料名包含不少于 4 字的文件名）。"""
    by_code = {i.code: i for i in its}
    for c in _CODE.findall(filename):
        if c.upper() in by_code:
            return by_code[c.upper()]
    stem = _norm(filename.rsplit(".", 1)[0])
    if not stem:
        return None
    hits = [i for i in its if _norm(i.name) and (_norm(i.name) in stem or (len(stem) >= 4 and stem in _norm(i.name)))]
    return max(hits, key=lambda i: len(i.name)) if hits else None


def _receipts(db: Session, project: Project) -> dict[str, MaterialReceipt]:
    return {r.item_code: r for r in db.scalars(select(MaterialReceipt).where(MaterialReceipt.project_id == project.id))}


def _row(db: Session, project: Project, code: str) -> MaterialReceipt:
    r = db.scalar(select(MaterialReceipt).where(MaterialReceipt.project_id == project.id,
                                                MaterialReceipt.item_code == code))
    if r is None:
        r = MaterialReceipt(project_id=project.id, item_code=code, status="missing", blocked_count=0)
        db.add(r)
    return r


def _effective(r: MaterialReceipt | None, evs: dict[str, Evidence]) -> str:
    """台账状态叠加证据现状：资料后来标为仅现场使用 → 已收未传；被删除 → 未提供。"""
    if r is None:
        return "missing"
    if r.status == "stored":
        ev = evs.get(r.evidence_code)
        if ev is None or ev.deleted_at is not None:
            return "missing"
        if ev.document is not None and ev.document.local_only:
            return "offline"
    return r.status


def ledger(db: Session, project: Project) -> dict:
    its = items(project)
    recs = _receipts(db, project)
    evs = {e.code: e for e in evidence.list_evidences(db, project) if e.kind == "document"}
    rows = []
    for i in its:
        r = recs.get(i.code)
        st = _effective(r, evs)
        rows.append({"code": i.code, "name": i.name, "provider": i.provider, "required": i.required,
                     "status": st, "status_name": MATERIAL_STATUS[st],
                     "evidence_code": r.evidence_code if r is not None and st == "stored" else "",
                     "note": r.note if r is not None else "", "blocked_count": r.blocked_count if r is not None else 0,
                     "updated_by": r.updated_by if r is not None else ""})
    linked = {r.evidence_code for r in recs.values() if r.evidence_code}
    counts = {k: sum(1 for x in rows if x["status"] == k) for k in MATERIAL_STATUS}
    return {"items": rows, "counts": counts,
            "required_open": sum(1 for x in rows if x["required"] and x["status"] in ("missing", "blocked")),
            "unlinked": [e.code for e in evs.values() if e.deleted_at is None and e.code not in linked],
            "refusal": refusal(db, project)}


def refusal(db: Session, project: Project) -> str:
    """不能导入客户资料的原因（A104 授权关口、严格档）；能导入为空串。界面据此灰掉入口。"""
    if project.tier == "strict":
        return evidence.STRICT_REFUSAL
    from . import intake
    return intake.data_refusal(db, project)


def intake_files(db: Session, user: User, project: Project, files: list[tuple[str, bytes, str]]) -> dict:
    """拖入多份客户资料。files：[(文件名, 内容, content_type)]。逐份返回结果；授权未签回或严格档整批拒绝。"""
    action = "project.material_intake"
    if not files:
        raise MaterialError(422, "没有选择文件")
    try:
        evidence._refuse_strict(db, user, project, action)
    except evidence.EvidenceError as e:
        raise MaterialError(e.status, e.detail) from e
    evidence._require_auth(db, user, project, action, MaterialError)
    its = items(project)
    results: list[dict] = []
    for filename, data, ctype in files:
        item = match(filename, its)
        out: dict = {"filename": evidence.clean_filename(filename), "item_code": item.code if item else "",
                     "item_name": item.name if item else ""}
        try:
            r = evidence.upload_document(db, user, project, filename, data, ctype,
                                         title=item.name if item else "")
        except evidence.EvidenceError as e:
            blocked = isinstance(e.detail, dict) and e.detail.get("blocked")
            out.update(result="blocked" if blocked else "duplicate" if e.status == 409 else "rejected",
                       status=e.status, detail=e.detail)
            if blocked and item is not None:
                row = _row(db, project, item.code)
                row.blocked_count = (row.blocked_count or 0) + 1
                if row.status != "stored":
                    row.status = "blocked"
                row.updated_by = user.username
                db.commit()
            results.append(out)
            continue
        out.update(result="stored", evidence_code=r.evidence.code)
        if item is not None:
            row = _row(db, project, item.code)
            if row.status != "stored" or not row.evidence_code:
                row.status, row.evidence_code = "stored", r.evidence.code
            row.updated_by = user.username
            db.commit()
        results.append(out)
    n = {k: sum(1 for x in results if x["result"] == k) for k in ("stored", "blocked", "duplicate", "rejected")}
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 files=len(files), matched=sum(1 for x in results if x["item_code"]), **n)
    return {"results": results, "ledger": ledger(db, project)}


def mark(db: Session, user: User, project: Project, code: str, status: str, note: str = "",
         evidence_code: str = "") -> dict:
    """人工改状态：已收未传（如客户只给现场看）、替代 / 不适用（写说明）、退回未提供、挂上已有资料（已入库）。"""
    action = "project.material_mark"
    item = next((i for i in items(project) if i.code == code.upper()), None)
    if item is None:
        raise MaterialError(404, "资料清单里没有这一项")
    if status not in MANUAL:
        raise MaterialError(422, "状态只能是未提供、已收未传、已入库、替代 / 不适用")
    note = note.strip()[:200]
    if status == "substitute" and not note:
        raise MaterialError(422, "替代 / 不适用请写一句说明（用什么替代或为什么不适用）")
    if note and guard.check(note).blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     reason="guard", item=item.code)
        raise MaterialError(422, "说明里含机密级内容（口令、密钥、IP 规划、个人信息等），没有保存")
    ev_code = ""
    if status == "stored":
        ev = evidence.get_evidence(db, project, evidence_code)
        if ev is None or ev.kind != "document" or ev.deleted_at is not None:
            raise MaterialError(422, "请选一份已入库的客户资料（D-xx）")
        ev_code = ev.code
    row = _row(db, project, item.code)
    row.status, row.evidence_code, row.note, row.updated_by = status, ev_code, note, user.username
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 item=item.code, status=status, evidence=ev_code, note_len=len(note))
    return next(x for x in ledger(db, project)["items"] if x["code"] == item.code)


def delete_for_project(db: Session, project_id: int) -> int:
    return db.execute(delete(MaterialReceipt).where(MaterialReceipt.project_id == project_id)).rowcount or 0
