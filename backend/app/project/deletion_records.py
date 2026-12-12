"""删除记录的只读视图与导出（六期 A151）。删除本身仍只经 app/project/deletion.py。

依据：docs/客户数据告知模板与合同条款.md 第六节第 2 条、第 X.3 条（甲方要求时提供删除记录）、法务审核要点第 4 条
（记录内容：对象、时间、操作人、确认人、备份处理）。
- audit_rows：给安全审计员核对删除是否按期、是否双人（发起人≠确认人）。只有编号、项目代号、类型、日期、
  发起人/确认人、是否逾期、备份清除期限；不含文号、撤销理由、计数和任何资料内容。
- export_docx：给咨询业务负责人（#1150 D18 起项目经理也可按本项目导出）交客户的《删除记录》Word，只含编号、日期、计数、确认人、备份清除日期；
  只读库内数据、不调模型；审计 project.deletion.export 只记条数、大小和哈希。
- certificate_docx（#1170）：终确认后的《删除确认书》Word（DC-编号），交客户签收；导出经 client_files.register() 登记
  （kind=deletion，ref=申请编号），在资料删除页的对客文件工作台里显示版本与哈希。只含编号、日期、范围、回流情况，不含文号与资料内容。
- 逾期：未完成的过了应完成日；已完成的完成日晚于应完成日。应完成日当天不算逾期。日期按服务器本地日期。
"""
from __future__ import annotations

import hashlib
import io
from datetime import date, timedelta

from docx import Document
from docx.shared import Pt
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.permissions import CONSULTANT, PROJECT_MANAGER, membership, roles_of
from ..models import Project, ProjectDeletion, User
from . import deletion

EXPORT_ACTION = "project.deletion.export"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
STATUS_NAMES = {deletion.PENDING: "待确认", deletion.CONFIRMED: "执行中", deletion.DONE: "已删除",
                deletion.CANCELLED: "已撤销"}
COUNT_NAMES = {
    "files": "对象存储文件", "documents": "资料", "evidences": "证据", "summary_cards": "摘要卡", "consents": "客户同意记录",
    "deliverables": "交付件", "signed_deliverables": "其中已签署", "section_versions": "章节版本",
    "deliverable_files": "交付件文件清单", "conversations": "对话", "messages": "消息", "runs": "交付链运行",
    "findings": "发现", "confirmations": "确认卡", "quality_reviews": "质量评审", "sign_offs": "签署记录",
    "sign_proofs": "签字凭证", "client_acks": "客户确认记录", "contract_cards": "合同要点卡", "customizations": "定制项",
    "change_orders": "变更单", "profile_values": "项目画像", "project_terms": "术语与关键数字",
    "survey_answers": "调研回传", "interview_schedules": "访谈日程", "meetings": "会议记录", "key_persons": "客户关键人",
    "material_receipts": "资料清单台账", "project_notices": "日报推送记录", "plan_mandays": "人日与计划版本", "members": "成员关系",
}


class RecordsError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def is_overdue(d: ProjectDeletion, today: date | None = None) -> bool:
    today = today or date.today()
    if d.status in deletion.OPEN:
        return today > d.due_by
    if d.status == deletion.DONE and d.completed_at is not None:
        return d.completed_at.date() > d.due_by
    return False


def _purged_by(d: ProjectDeletion) -> date | None:
    if d.status != deletion.DONE or d.completed_at is None:
        return None
    return d.completed_at.date() + timedelta(days=get_settings().backup_keep_days)


def audit_rows(db: Session, today: date | None = None) -> list[dict]:
    rows = db.scalars(select(ProjectDeletion).order_by(ProjectDeletion.id.desc()).limit(500))
    return [{"id": d.id, "project_code": d.project.code, "kind": d.kind, "kind_name": deletion.KIND_NAMES[d.kind],
             "status": d.status, "status_name": STATUS_NAMES.get(d.status, d.status),
             "requested_on": d.requested_at.date() if d.requested_at else None, "due_by": d.due_by,
             "completed_on": d.completed_at.date() if d.completed_at else None,
             "requested_by": d.requested_by, "confirmed_by": d.confirmed_by,
             "same_person": bool(d.confirmed_by) and d.confirmed_by == d.requested_by,
             "overdue": is_overdue(d, today), "backups_purged_by": _purged_by(d)} for d in rows]


def export_records(db: Session, user: User, project_code: str | None) -> list[ProjectDeletion]:
    """已完成删除记录的导出：负责人可导全部或按项目；#1150 D18 项目经理可按项目导自己项目的。

    其他人 403（审计 denied）；带项目代号但不是该项目成员的顾问 404（不暴露项目是否存在）。
    """
    if not deletion._is_lead(db, user):
        _require_manager(db, user, project_code)
    stmt = select(ProjectDeletion).where(ProjectDeletion.status == deletion.DONE).order_by(ProjectDeletion.id)
    if project_code:
        stmt = stmt.join(Project, Project.id == ProjectDeletion.project_id).where(Project.code == project_code)
    rows = list(db.scalars(stmt))
    if not rows:
        raise RecordsError(404, "没有已完成的删除记录")
    return rows


def _require_manager(db: Session, user: User, project_code: str | None) -> None:
    roles = roles_of(db, user.id)
    p = db.scalar(select(Project).where(Project.code == project_code)) if project_code else None
    m = membership(db, p.id, user.id) if p is not None and CONSULTANT in roles else None
    if project_code and CONSULTANT in roles and m is None:
        audit.record(db, actor=user.username, action=EXPORT_ACTION, result="denied", reason="not_member")
        raise RecordsError(404, "项目不存在")
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action=EXPORT_ACTION, result="denied", reason="not_project_lead",
                     project_code=project_code or "")
        raise RecordsError(403, "只有咨询业务负责人或本项目的项目经理能导出删除记录")


def _counts_text(counts: dict | None) -> str:
    parts = [f"{COUNT_NAMES.get(k, k)} {v}" for k, v in (counts or {}).items() if v]
    return "、".join(parts) or "无"


def export_docx(rows: list[ProjectDeletion]) -> bytes:
    doc = Document()
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.add_heading("项目资料删除记录", level=1)
    doc.add_paragraph("依据合同数据处理条款（保留与删除），列出平台已完成的项目资料删除。本记录由平台自动生成并经咨询业务负责人"
                      "确认，只含编号、日期、计数、确认人和备份清除日期，不含任何客户资料内容。")
    doc.add_paragraph("删除范围：" + "；".join(deletion.SCOPE) + "。")
    tbl = doc.add_table(rows=1, cols=8)
    tbl.style = "Table Grid"
    heads = ("编号", "项目代号", "类型", "应完成日", "完成日", "删除计数", "确认人", "备份清除日")
    for cell, h in zip(tbl.rows[0].cells, heads, strict=True):
        cell.text = h
    for d in rows:
        c = tbl.add_row().cells
        c[0].text, c[1].text, c[2].text = f"#{d.id}", d.project.code, deletion.KIND_NAMES[d.kind]
        c[3].text = d.due_by.isoformat()
        c[4].text = d.completed_at.date().isoformat() if d.completed_at else "—"
        c[5].text = _counts_text(d.counts)
        c[6].text = d.confirmed_by or "—"
        purged = _purged_by(d)
        c[7].text = purged.isoformat() if purged else "—"
    doc.add_paragraph("备份中的副本在下一轮覆盖周期内清除，最迟为上表“备份清除日”。审计日志只有编号、计数和哈希，不含客户内容。")
    doc.add_paragraph("乙方（咨询方）咨询业务负责人：____________　日期：____________")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def certificate_docx(d: ProjectDeletion) -> bytes:
    """#1170 删除确认书：终确认后生成，删除在后台执行，完成后以删除记录为准。"""
    no = deletion.certificate_no(d)
    if not no:
        raise RecordsError(409, "终确认后才有删除确认书")
    p = d.project
    doc = Document()
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.add_heading(f"删除确认书 {no}", level=1)
    doc.add_paragraph("依据《客户数据授权与告知书》及合同数据处理条款（保留与删除），乙方确认按约定删除本项目在平台留存的客户资料，"
                      "请甲方核对后签收。本确认书只记录删除事实，不含任何客户资料内容。")
    tbl = doc.add_table(rows=0, cols=2)
    tbl.style = "Table Grid"
    rows = (("确认书编号", no), ("项目代号", p.code), ("删除类型", deletion.KIND_NAMES.get(d.kind, d.kind)),
            ("发起人", d.requested_by), ("发起日期", d.requested_at.date().isoformat() if d.requested_at else "—"),
            ("终确认人（咨询业务负责人）", d.confirmed_by or "—"),
            ("终确认日期", d.confirmed_at.date().isoformat() if d.confirmed_at else "—"),
            ("应完成日", d.due_by.isoformat()),
            ("完成日", d.completed_at.date().isoformat() if d.completed_at else "删除执行中，完成后见删除记录"),
            ("删除计数", _counts_text(d.counts) if d.status == deletion.DONE else "删除完成后见删除记录"),
            ("经验回流情况", deletion.FLOWBACK.get(d.flowback, "—")
             + (f"（投料编号 {', '.join(map(str, d.flowback_refs))}）" if d.flowback_refs else "")))
    for k, v in rows:
        c = tbl.add_row().cells
        c[0].text, c[1].text = k, v
    doc.add_heading("删除范围", level=2)
    for x in deletion.SCOPE:
        doc.add_paragraph(x, style="List Bullet")
    doc.add_heading("平台保留", level=2)
    for x in deletion.KEPT:
        doc.add_paragraph(x, style="List Bullet")
    doc.add_paragraph(f"备份中的副本在下一轮覆盖周期内清除（删除完成后 {get_settings().backup_keep_days} 天内）。")
    doc.add_heading("签字", level=2)
    doc.add_paragraph("乙方（咨询方）咨询业务负责人：____________　日期：____________")
    doc.add_paragraph("甲方（客户）签收：____________　日期：____________")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
