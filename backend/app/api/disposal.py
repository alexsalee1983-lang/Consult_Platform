"""六期 A120 ⑳ 数据处置与归档。要求业务角色；只有项目成员能用，非成员 404。

GET  /api/projects/{code}/disposal          处置清单（类别、数量、处置方式）、授权台账、保留承诺、确认状态、结项关口 n / 2、是否归档
POST /api/projects/{code}/disposal/confirm  项目经理确认处置清单（删除二次确认：delete_confirmed + project_code）
POST /api/projects/{code}/disposal/delete-request  项目经理发起资料删除（project_code + declared；验收、复盘、归档完成后），
                                            咨询业务负责人在 /api/deletions 终确认（六期 #965）
GET  /api/projects/{code}/disposal/export   《数据处置确认书》Word（清单确认有效后）
客户签收上传复用 POST /api/projects/{code}/sign-proofs（kind=disposal，文件不保存）。规则见 app/project/disposal.py。
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core import audit
from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import disposal as svc

router = APIRouter(prefix="/api/projects", tags=["disposal"], dependencies=[Depends(require_business)])


class ConfirmIn(BaseModel):
    delete_confirmed: bool = False
    project_code: str = ""


@router.get("/{code}/disposal")
def inventory(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.inventory(db, project_for_member(db, code, user))


@router.post("/{code}/disposal/confirm")
def confirm(code: str, body: ConfirmIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.confirm(db, user, p, body.delete_confirmed, body.project_code)
    except svc.DisposalError as e:
        raise HTTPException(e.status, e.detail) from e


class DeleteRequestIn(BaseModel):
    project_code: str = ""
    declared: bool = False


@router.post("/{code}/disposal/delete-request", status_code=201)
def delete_request(code: str, body: DeleteRequestIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.request_delete(db, user, p, body.project_code, body.declared)
    except svc.DisposalError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/disposal/export")
def export(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    try:
        svc.require_confirmed(db, p)
    except svc.DisposalError as e:
        raise HTTPException(e.status, e.detail) from e
    inv = svc.inventory(db, p)
    data = svc.export_docx(p, inv)
    audit.record(db, actor=user.username, action=svc.EXPORT_ACTION, result="allowed", project_code=p.code,
                 rows=len(inv["items"]), list_hash=inv["list_hash"], size=len(data), sha256=svc.digest(data)[:16])
    db.commit()
    name = f"{p.code}-数据处置确认书.docx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f"attachment; filename=\"{p.code}-disposal.docx\"; "
                             f"filename*=UTF-8''{quote(name)}", "Cache-Control": "no-store"})
