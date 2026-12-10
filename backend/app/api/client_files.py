"""六期 D10（#1160）：对客文件统一工作台——外发登记与导入离线修改 / 客户批注。要求业务角色；非成员一律 404。

GET  /api/projects/{code}/client-files                 外发登记（各对客文件每次导出的版本、哈希、操作人、时间）与类别
POST /api/projects/{code}/client-files/{kind}/import   导入离线修改或客户批注过的 Word（multipart：file，可带 ref、base），
                                                       与当前版本逐段对照，只返回差异和批注，不落库

导出仍走各文件原有接口，出文件后自动登记（app/project/client_files.py register）。
"""
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import Project, User
from ..project import acceptance_check, disposal, interview_plan, pm_line, requirements, word_return
from ..project import client_files as svc

router = APIRouter(prefix="/api/projects", tags=["client-files"], dependencies=[Depends(require_business)])


@router.get("/{code}/client-files")
def client_files(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.ledger(db, project_for_member(db, code, user))


def _base(db: Session, p: Project, kind: str, ref: str, base: str) -> list[str]:
    """当前版本的逐段文字：周报用页面上正在编辑的正文（没传则用平台草稿），其余按当前数据重出文件。"""
    if kind == "weekly":
        return svc.text_lines(base or pm_line.weekly_report(db, p)["text"])
    try:
        if kind == "interview":
            return svc.base_lines(interview_plan.build_docx(db, p)[0])
        if kind == "acceptance":
            return svc.base_lines(acceptance_check.export_docx(p, acceptance_check.table(db, p)))
        if kind == "disposal":
            disposal.require_confirmed(db, p)
            return svc.base_lines(disposal.export_docx(p, disposal.inventory(db, p)))
        if kind == "change_order":
            o = requirements.get_change_order(db, p, int(ref)) if ref.isdigit() else None
            return svc.base_lines(requirements.export_docx(db, p, o)) if o else []
    except (disposal.DisposalError, requirements.RequirementError):
        return []                      # 当前还出不了文件：全部按新增列出
    return []


@router.post("/{code}/client-files/{kind}/import")
def import_offline(code: str, kind: str, file: UploadFile | None = File(default=None), ref: str = Form(default=""),
                   base: str = Form(default="", max_length=pm_line.MAX_TEXT),
                   db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)          # 先判成员（非成员 404），再看文件
    if kind not in svc.KINDS:
        raise HTTPException(404, "没有这类对客文件")
    if file is None:
        raise HTTPException(422, "请选择改过或带客户批注的 Word 文件")
    data = file.file.read(word_return.MAX_BYTES + 1)
    try:
        lines = _base(db, p, kind, ref, base) if svc.KINDS[kind][1] == "docx" else []
        return svc.read_offline(db, user, p, kind, data, lines, ref)
    except svc.ClientFileError as e:
        raise HTTPException(e.status, e.detail) from e
