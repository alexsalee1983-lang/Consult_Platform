"""启动包会前版（六期 A102）。要求业务角色；只有项目成员能看，非成员 404。

GET /api/projects/{code}/kickoff-pack              四件清单、“请您确认”A～G 预填与来源、右栏（存疑、黄金样例差异、质量门）
GET /api/projects/{code}/kickoff-pack/export       内部评审签字（D1 已签署）后一键导出全部（zip；未签 409）
GET /api/projects/{code}/kickoff-pack/{item}       下载单件：confirm_sheet 确认单 / notice 授权与告知书（Word）
规则见 app/project/kickoff_pack.py。
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import export as export_svc
from ..project import kickoff_pack as svc

router = APIRouter(prefix="/api/projects", tags=["kickoff-pack"], dependencies=[Depends(require_business)])


def _file(name: str, data: bytes, mime: str) -> Response:
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f"attachment; filename=\"kickoff\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store"})


@router.get("/{code}/kickoff-pack")
def view(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.view(db, project_for_member(db, code, user))


@router.get("/{code}/kickoff-pack/export")
def export_all(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    try:
        data = svc.export_all(db, user, p)
    except svc.PackError as e:
        raise HTTPException(e.status, e.detail) from e
    return _file(f"{p.code}-启动包会前版.zip", data, "application/zip")


@router.get("/{code}/kickoff-pack/{item}")
def download(code: str, item: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    try:
        name, data = svc.download(db, p, item)
    except svc.PackError as e:
        raise HTTPException(e.status, e.detail) from e
    return _file(name, data, export_svc.MIME)
