"""六期 A119 ⑲ 验收对照。要求业务角色；只有项目成员能用，非成员 404。

GET /api/projects/{code}/acceptance-check         合同交付件与验收标准逐条对照平台证据、缺证据条目、关口 ③ 简况（#1503）
GET /api/projects/{code}/acceptance-check/export  验收单 Word（含对照表与签字栏）
客户签字验收单上传复用 POST /api/projects/{code}/sign-proofs（kind=acceptance，文件不保存）；
项目管理任务与验收标准逐条确认复用 POST /api/projects/{code}/closeout/acceptance（项目经理）。规则见 app/project/acceptance_check.py。
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from ..core import audit
from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import acceptance_check as svc
from ..project import client_files

router = APIRouter(prefix="/api/projects", tags=["acceptance"], dependencies=[Depends(require_business)])


@router.get("/{code}/acceptance-check")
def table(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.table(db, project_for_member(db, code, user))


@router.get("/{code}/acceptance-check/export")
def export(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    t = svc.table(db, p)
    data = svc.export_docx(p, t, db, user.username)
    audit.record(db, actor=user.username, action="acceptance.export", result="allowed", project_code=p.code,
                 rows=len(t["deliverables"]) + len(t["criteria"]), missing=t["missing"], size=len(data),
                 sha256=svc.digest(data)[:16])
    db.commit()
    name = f"{p.code}-验收单.docx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={**client_files.register(db, user, p, "acceptance", data),
                             "Content-Disposition": f"attachment; filename=\"{p.code}-acceptance.docx\"; "
                             f"filename*=UTF-8''{quote(name)}", "Cache-Control": "no-store"})
