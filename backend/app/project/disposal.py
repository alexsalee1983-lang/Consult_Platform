"""六期 A120 ⑳ 数据处置与归档（docs/项目交付整体框架.md v0.3 ⑳、示意 36；兑现 docs/客户数据告知模板与合同条款.md 第六节、X.3）。

1. 处置清单 inventory()：按授权台账（A104 / A79，只读）与保留承诺列客户资料类别、数量与处置方式：
   - 删除：客户资料原件、证据、摘要卡、章节版本、对话、运行记录——走删除约定（app/project/deletion.py，
     保留期到期由平台发起、咨询业务负责人确认；客户书面要求可提前删除），凭证为删除记录；本模块不直接删数据；
   - 按合同归档：已签字交付件（严格档只归档占位符版本）；
   - 保留：审计日志（只有编号、计数和哈希，不含客户原文）；
   - 严格档另列“现场设备上的客户资料”（平台未接收），现场删除并由客户对接人确认。
   计数只取 deletion.pending_counts 同一套口径，清单不含任何正文。
2. 确认 confirm()：只有项目经理；删除项须二次确认（勾选“确认删除” + 输入项目代号）；审计 disposal.confirm 记清单哈希与计数，
   清单（计数）变了旧确认自动失效，须重新确认。
3. 《数据处置确认书》Word export_docx()：确认有效后才导出，只读库内数据、不调模型；审计 disposal.export 只记行数与哈希。
5. 资料删除两步（六期 #965，54-v4 定稿）：收尾顺序 验收 → 复盘 → 归档 → 处置；steps() 给前三步完成情况
   （验收＝验收标准逐条勾完且验收单签回，终止 / 提前结项的不要求；复盘＝已提交或已跳过；归档＝处置清单已确认且未变），
   三步都完成后项目经理才能 request_delete() 发起（再输项目代号 + 勾声明），删除申请仍只经 deletion.py 建，
   由咨询业务负责人在“资料删除”终确认（再输代号 + 勾声明）。
4. 客户签收：复用 sign-proofs（kind=disposal，文件不保存，只记状态与哈希），处置清单确认有效后才收（client_docs.add_proof 调 require_confirmed）；
   验收单（A119，kind=acceptance）与数据处置确认书都登记后结项关口 2 / 2 → 项目归档（审计 project.archive，只记一次）。
"""
from __future__ import annotations

import hashlib
import io
import json

from docx import Document
from docx.shared import Pt
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import PROJECT_MANAGER, membership
from ..models import AuditLog, Project, User
from . import client_docs, deletion, intake

CONFIRM_ACTION, EXPORT_ACTION, ARCHIVE_ACTION = "disposal.confirm", "disposal.export", "project.archive"
GATE_KINDS = ("acceptance", "disposal")          # 结项关口两份：验收单（A119）、数据处置确认书（A120）
METHODS = {
    "delete": "删除（按删除约定：保留期到期由平台发起、咨询业务负责人确认；客户书面要求可提前删除）",
    "archive": "按合同归档（签字版随项目档案归档，平台副本随删除一并删除）",
    "retain": "保留（审计日志只有编号、计数和哈希，不含客户原文）",
    "onsite": "现场删除，由客户对接人现场确认（验收后 5 个工作日内）",
}
PROOF_OF = {"delete": "删除记录（编号、日期、计数、确认人）", "archive": "归档登记", "retain": "—",
            "onsite": "现场删除确认单"}
# (计数键, 类别名, 处置方式)；计数键与 deletion.pending_counts 一致
CATEGORIES = (
    ("documents", "客户资料原件与解析结果", "delete"),
    ("evidences", "证据（资料、访谈纪要、现场观察）", "delete"),
    ("summary_cards", "严格档摘要卡", "delete"),
    ("section_versions", "交付件章节版本与过程稿", "delete"),
    ("conversations", "顾问与 Agent 的对话", "delete"),
    ("runs", "交付链运行记录", "delete"),
    ("signed_deliverables", "已签字交付件", "archive"),
)


class DisposalError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def _items(db: Session, p: Project) -> list[dict]:
    counts = deletion.pending_counts(db, p)
    rows = [{"key": k, "name": n, "count": counts[k], "method": m} for k, n, m in CATEGORIES]
    if p.tier == "strict":
        rows[6]["name"] = "已签字交付件（占位符版本）"
        rows.append({"key": "onsite", "name": "现场设备上的客户资料（平台未接收）", "count": None, "method": "onsite"})
    n_audit = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.project_code == p.code)) or 0
    rows.append({"key": "audit", "name": "审计日志", "count": n_audit, "method": "retain"})
    for r in rows:
        r["method_name"], r["proof"] = METHODS[r["method"]], PROOF_OF[r["method"]]
    return rows


def _hash(items: list[dict]) -> str:
    # 审计日志条数随操作增长，不进哈希（否则确认这一下就让清单失效）
    body = [(r["key"], r["count"], r["method"]) for r in items if r["key"] != "audit"]
    return hashlib.sha256(json.dumps(body, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _last(db: Session, p: Project, action: str) -> AuditLog | None:
    return db.scalars(select(AuditLog).where(AuditLog.project_code == p.code, AuditLog.action == action,
                                             AuditLog.result == "allowed").order_by(AuditLog.id.desc())).first()


def _confirmed(db: Session, p: Project, list_hash: str) -> dict | None:
    row = _last(db, p, CONFIRM_ACTION)
    if row is None:
        return None
    d = json.loads(row.detail or "{}")
    return {"by": row.actor, "at": row.at.isoformat() if row.at else None,
            "valid": d.get("list_hash") == list_hash}


def gate(db: Session, p: Project) -> dict:
    kinds = {x.kind for x in client_docs.list_proofs(db, p)}
    got = {k: k in kinds for k in GATE_KINDS}
    return {"done": sum(got.values()), "total": len(GATE_KINDS),
            "acceptance_signed": got["acceptance"], "disposal_signed": got["disposal"]}


def _ledger(db: Session, p: Project) -> list[dict]:
    return [{"kind": k, "kind_name": intake.AUTH_KINDS.get(k, k), "status": r.status,
             "status_name": intake.AUTH_STATUS.get(r.status, r.status), "signed_on": r.signed_on.isoformat()}
            for k, r in sorted(intake.auth_state(db, p).items())]


STEP_NAMES = {"accept": "验收", "retro": "复盘", "archive": "归档"}


def steps(db: Session, p: Project, list_hash: str | None = None) -> list[dict]:
    from . import closeout
    if p.terminated_on is not None:
        accepted = True                                  # 终止 / 提前结项没有验收单
    else:
        kinds = {x.kind for x in client_docs.list_proofs(db, p)}
        accepted = "acceptance" in kinds and not any(not i["checked"] for i in closeout.acceptance_items(db, p))
    c = _confirmed(db, p, list_hash or _hash(_items(db, p)))
    done = {"accept": accepted, "retro": bool(p.retro_state), "archive": bool(c and c["valid"])}
    return [{"key": k, "name": n, "done": done[k]} for k, n in STEP_NAMES.items()]


def inventory(db: Session, p: Project) -> dict:
    items = _items(db, p)
    h = _hash(items)
    st = steps(db, p, h)
    dels = deletion.list_for_project(db, p)
    arch = _last(db, p, ARCHIVE_ACTION)
    g = gate(db, p)
    return {"items": items, "list_hash": h, "confirmed": _confirmed(db, p, h), "ledger": _ledger(db, p),
            "retention": {"retention_months": p.retention_months,
                          "accepted_on": p.accepted_on.isoformat() if p.accepted_on else None,
                          "deletion_due_on": p.deletion_due_on.isoformat() if p.deletion_due_on else None},
            "deletion": ({"id": dels[0].id, "status": dels[0].status, "kind_name": deletion.KIND_NAMES[dels[0].kind]}
                         if dels else None),
            "steps": st, "can_request_delete": (p.deleted_at is None and all(x["done"] for x in st)
                                                 and deletion.open_request(db, p.id) is None),
            "tier": p.tier, "gate": g, "archived": g["done"] == g["total"],
            "archived_at": arch.at.isoformat() if arch and arch.at else None,
            "proof_kind": "disposal"}


def confirm(db: Session, user: User, p: Project, delete_confirmed: bool, project_code: str) -> dict:
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action=CONFIRM_ACTION, result="denied", project_code=p.code,
                     reason="not_manager")
        db.commit()
        raise DisposalError(403, "只有本项目的项目经理能确认数据处置清单")
    if p.deleted_at is not None:
        raise DisposalError(409, "项目资料已删除")
    if not delete_confirmed:
        raise DisposalError(422, "请勾选“确认按删除约定删除上列客户资料”")
    if project_code.strip() != p.code:
        raise DisposalError(422, "二次确认：请输入本项目代号")
    items = _items(db, p)
    h = _hash(items)
    audit.record(db, actor=user.username, action=CONFIRM_ACTION, result="allowed", project_code=p.code,
                 list_hash=h, counts={r["key"]: r["count"] for r in items if r["key"] != "audit"})
    db.commit()
    return inventory(db, p)


def request_delete(db: Session, user: User, p: Project, project_code: str, declared: bool) -> dict:
    """两步删除第一步：项目经理发起（输项目代号 + 勾声明；验收、复盘、归档未完成不能发起）。"""
    action = "project.deletion.request"
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code,
                     reason="not_manager")
        db.commit()
        raise DisposalError(403, "只有本项目的项目经理能发起资料删除")
    if p.deleted_at is not None:
        raise DisposalError(409, "项目资料已删除")
    if not declared:
        raise DisposalError(422, "请勾选确认声明：本人确认验收、复盘、归档已完成，可以进入处置")
    if project_code.strip() != p.code:
        raise DisposalError(422, "请输入本项目代号")
    if todo := [x["name"] for x in steps(db, p) if not x["done"]]:
        raise DisposalError(409, f"{'、'.join(todo)}完成后才能发起资料删除")
    try:
        d = deletion.request_closeout(db, user, p)
    except deletion.DeletionError as e:
        raise DisposalError(e.status, e.detail) from e
    return {"id": d.id, "kind": d.kind, "status": d.status, "requested_by": d.requested_by,
            "due_by": d.due_by.isoformat()}


def require_confirmed(db: Session, p: Project) -> None:
    """导出确认书、登记客户签收前：处置清单须已确认且未变。"""
    c = _confirmed(db, p, _hash(_items(db, p)))
    if c is None or not c["valid"]:
        raise DisposalError(409, "先由项目经理确认数据处置清单（清单变化后须重新确认）")


def after_proof(db: Session, user: User, p: Project) -> None:
    """登记签收件后：结项关口 2 / 2 即项目归档（只记一次）。"""
    if gate(db, p)["done"] == len(GATE_KINDS) and _last(db, p, ARCHIVE_ACTION) is None:
        audit.record(db, actor=user.username, action=ARCHIVE_ACTION, result="allowed", project_code=p.code,
                     gate="2/2")
        db.commit()


def export_docx(p: Project, inv: dict) -> bytes:
    doc = Document()
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.add_heading(f"{p.code} 数据处置确认书", level=1)
    doc.add_paragraph("依据《客户数据授权与告知书》及合同数据处理条款，列出本项目平台留存的客户资料类别、数量与处置方式，"
                      "请双方核对后签字。本确认书只记录数据处置事实。")
    doc.add_heading("一、授权台账与保留承诺", level=2)
    for r in inv["ledger"]:
        doc.add_paragraph(f"{r['kind_name']}：{r['status_name']}（{r['signed_on']}）")
    ret = inv["retention"]
    doc.add_paragraph(f"保留期：验收后 {ret['retention_months']} 个月；验收日 {ret['accepted_on'] or '未登记'}；"
                      f"到期删除日 {ret['deletion_due_on'] or '验收登记后确定'}。")
    doc.add_heading("二、处置清单", level=2)
    tbl = doc.add_table(rows=1, cols=5)
    tbl.style = "Table Grid"
    for cell, h in zip(tbl.rows[0].cells, ("序号", "资料类别", "数量", "处置方式", "凭证"), strict=True):
        cell.text = h
    for i, r in enumerate(inv["items"], 1):
        cells = tbl.add_row().cells
        cells[0].text, cells[1].text = str(i), r["name"]
        cells[2].text = "—" if r["count"] is None else str(r["count"])
        cells[3].text, cells[4].text = r["method_name"], r["proof"]
    doc.add_heading("三、说明", level=2)
    doc.add_paragraph("删除完成后，平台生成删除记录（编号、日期、计数、确认人），甲方需要时由乙方提供；"
                      "备份中的副本在下一轮覆盖周期内清除。法律法规要求保留的工作底稿按合同保密义务继续保护。")
    doc.add_heading("四、签字", level=2)
    doc.add_paragraph("甲方（客户）代表：____________　日期：____________")
    doc.add_paragraph("乙方（咨询方）项目经理：____________　日期：____________")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
