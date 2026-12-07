"""⑮ 目标方案与实施路线图（六期 A115）。要求业务角色；只有项目成员能看，非成员一律 404。

GET /api/projects/{code}/plan/workpage                       D5 + D7 一个工作页：章节知识可写点、只放待你处理、路线图概要
GET /api/projects/{code}/plan/sections/{dcode}/{seq}/writable 起草前再取一次该章可写状态（现算；勉强只出骨架）
GET /api/projects/{code}/plan/roadmap                        路线图出图数据（短 / 中 / 长期甘特、四要素校验、追溯 D4 发现）
GET /api/projects/{code}/plan/export.docx                    D5 + D7 合成一份 Word
GET /api/projects/{code}/plan/review.pptx                    评审 PPT（复用中期汇报抽页版式）
规则见 app/project/plan_d5d7.py。
"""
from typing import NoReturn
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import export, export_pptx
from ..project import plan_d5d7 as svc

router = APIRouter(prefix="/api/projects", tags=["plan-d5d7"], dependencies=[Depends(require_business)])


def _raise(e: svc.PlanError) -> NoReturn:
    raise HTTPException(e.status, e.detail) from e


def _file(r: export.ExportResult, code: str, ascii_name: str, mime: str) -> Response:
    return Response(r.data, media_type=mime, headers={
        "Content-Disposition": f"attachment; filename=\"{code}-{ascii_name}\"; filename*=UTF-8''{quote(r.filename)}",
        "X-Export-Id": r.export_id, "Cache-Control": "no-store"})


@router.get("/{code}/plan/workpage")
def workpage(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.workpage(db, project_for_member(db, code, user))


@router.get("/{code}/plan/sections/{dcode}/{seq}/writable")
def writable(code: str, dcode: str, seq: int, db: Session = Depends(get_db),
             user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.writable(db, p, dcode, seq)
    except svc.PlanError as e:
        _raise(e)


@router.get("/{code}/plan/roadmap")
def roadmap(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.roadmap(db, project_for_member(db, code, user))


@router.get("/{code}/plan/export.docx")
def export_docx(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    try:
        r = svc.export_docx(db, user, p)
    except svc.PlanError as e:
        _raise(e)
    return _file(r, p.code, "plan.docx", export.MIME)


@router.get("/{code}/plan/review.pptx")
def review_pptx(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    try:
        r = svc.review_pptx(db, user, p)
    except svc.PlanError as e:
        _raise(e)
    return _file(r, p.code, "plan-review.pptx", export_pptx.MIME)
