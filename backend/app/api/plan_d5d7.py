"""⑮ 目标方案与实施路线图（六期 A115）。要求业务角色；只有项目成员能看，非成员一律 404。

GET /api/projects/{code}/plan/workpage                       D5 + D7 一个工作页：章节知识可写点、只放待你处理、路线图概要
GET /api/projects/{code}/plan/sections/{dcode}/{seq}/writable 起草前再取一次该章可写状态（现算；勉强只出骨架）
GET /api/projects/{code}/plan/roadmap                        路线图出图数据（短 / 中 / 长期甘特、四要素校验、追溯 D4 发现）
GET /api/projects/{code}/plan/export.docx                    D5 + D7 合成一份 Word
GET /api/projects/{code}/plan/review.pptx                    评审 PPT（复用中期汇报抽页版式）
⑰ 方案评审回流（六期 A117，借 A103 会议表 kind review；规则见 app/project/plan_review.py）：
GET  /api/projects/{code}/plan/review-return                 最近一次回流（含意见）、评审意见处理表、设计 → 验收关口
POST /api/projects/{code}/plan/review-return                 建回流，未确认的直接返回它
POST /api/projects/{code}/plan/review-return/opinions        录入一条评审意见 {text, target}（严格档不收原文）
POST /api/projects/{code}/plan/review-return/items/{iid}     处理：accept / change_order / rework（路线图措施 accept 带
                                                             start_month、months）
GET  /api/projects/{code}/plan/review-return/preview         确认前影响预览：下游刷新、重排后的甘特、资源与依赖冲突
POST /api/projects/{code}/plan/review-return/confirm         项目经理确认并刷新（其他成员 403）
规则见 app/project/plan_d5d7.py。
"""
from typing import NoReturn
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import export, export_pptx
from ..project import plan_d5d7 as svc
from ..project import plan_review as review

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


# ---- ⑰ 方案评审回流（六期 A117） ----

class OpinionIn(BaseModel):
    text: str = Field(default="", max_length=review.MAX_TEXT * 2)
    target: str = Field(max_length=32)


class MarkIn(BaseModel):
    result: str = Field(max_length=16)
    value: str = Field(default="", max_length=review.MAX_TEXT * 2)
    start_month: int | None = Field(default=None, ge=1, le=99)
    months: int | None = Field(default=None, ge=1, le=99)


def _review(e: review.ReviewError) -> NoReturn:
    raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/plan/review-return")
def review_current(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    m = review.current(db, p)
    return {"meeting": review.meeting_out(db, p, m) if m is not None else None,
            "table": {"head": review.TABLE_HEAD, "rows": review.table_rows(db, p, m)},
            "gate": review.gate(db, p), "targets": review.targets(db, p),
            "can_confirm": m is not None and m.status == "open" and review.confirm_blocked(db, p, user) is None}


@router.post("/{code}/plan/review-return")
def review_open(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return review.meeting_out(db, p, review.open_return(db, user, p))
    except review.ReviewError as e:
        _review(e)


@router.post("/{code}/plan/review-return/opinions")
def review_opinion(code: str, body: OpinionIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        item = review.add_opinion(db, user, p, body.text, body.target)
        return review.item_out(item, p.tier == "strict", review.measure_titles(db, p))
    except review.ReviewError as e:
        _review(e)


@router.post("/{code}/plan/review-return/items/{iid}")
def review_mark(code: str, iid: int, body: MarkIn, db: Session = Depends(get_db),
                user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        item = review.mark(db, user, p, iid, body.result, body.value, body.start_month, body.months)
        return review.item_out(item, p.tier == "strict", review.measure_titles(db, p))
    except review.ReviewError as e:
        _review(e)


@router.get("/{code}/plan/review-return/preview")
def review_preview(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return review.preview(db, p)
    except review.ReviewError as e:
        _review(e)


@router.post("/{code}/plan/review-return/confirm")
def review_confirm(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return review.confirm(db, user, p)
    except review.ReviewError as e:
        _review(e)
