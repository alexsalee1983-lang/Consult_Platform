"""D4 工作页与中期汇报（六期 A113）。要求业务角色；只有项目成员能看，非成员一律 404。

GET  /api/projects/{code}/d4/workpage                          D4 文稿型骨架：章节知识可写点、只放待你处理、附录发现表与热力图
GET  /api/projects/{code}/d4/midterm.pptx?version=mgmt|dept     中期汇报 PPT（D4 抽页：结论 + 热力图 + 前 5 项高风险 + 请您确认；部门版加分领域差距）
GET  /api/projects/{code}/d4/midterm-return                    最近一次中期汇报回流（含确认项），没有为 null
POST /api/projects/{code}/d4/midterm-return                    建回流（借 A103 会议表，kind midterm），未确认的直接返回它
POST /api/projects/{code}/d4/midterm-return/items/{iid}        逐项点选：发现 accept / evidence / reword（带 value）；
                                                               新增章节、口径 none / change（带 value）
GET  /api/projects/{code}/d4/midterm-return/preview            确认前影响预览（不落库）
POST /api/projects/{code}/d4/midterm-return/confirm            项目经理确认并刷新（其他成员 403）
规则见 app/project/d4_midterm.py。
"""
from typing import NoReturn
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import d4_midterm as svc
from ..project import client_files, export_pptx

router = APIRouter(prefix="/api/projects", tags=["d4-midterm"], dependencies=[Depends(require_business)])


class MarkIn(BaseModel):
    result: str = Field(max_length=16)
    value: str = Field(default="", max_length=svc.MAX_VALUE * 2)


def _raise(e: svc.MidtermError) -> NoReturn:
    raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/d4/workpage")
def workpage(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.workpage(db, project_for_member(db, code, user))


@router.get("/{code}/d4/midterm.pptx")
def midterm_pptx(code: str, version: str = Query(default="mgmt", pattern="^(mgmt|dept)$"),
                 db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    try:
        r = svc.midterm_pptx(db, user, p, version)
    except svc.MidtermError as e:
        _raise(e)
    return Response(r.data, media_type=export_pptx.MIME, headers={
        "Content-Disposition": f"attachment; filename=\"{p.code}-midterm.pptx\"; filename*=UTF-8''{quote(r.filename)}",
        **client_files.register(db, user, p, "midterm", r.data, version, export_id=r.export_id),
        "Cache-Control": "no-store"})


@router.get("/{code}/d4/midterm-return")
def current(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    m = svc.current(db, p)
    return {"meeting": svc.meeting_out(db, m) if m is not None else None}


@router.post("/{code}/d4/midterm-return")
def open_return(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.meeting_out(db, svc.open_return(db, user, p))
    except svc.MidtermError as e:
        _raise(e)


@router.post("/{code}/d4/midterm-return/items/{iid}")
def mark(code: str, iid: int, body: MarkIn, db: Session = Depends(get_db),
         user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc._item_out(svc.mark(db, user, p, iid, body.result, body.value))
    except svc.MidtermError as e:
        _raise(e)


@router.get("/{code}/d4/midterm-return/preview")
def preview(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.preview(db, p)
    except svc.MidtermError as e:
        _raise(e)


@router.post("/{code}/d4/midterm-return/confirm")
def confirm(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.confirm(db, user, p)
    except svc.MidtermError as e:
        _raise(e)
