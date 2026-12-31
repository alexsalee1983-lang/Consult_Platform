"""⑮ 目标方案与实施路线图（六期 A115）。要求业务角色；只有项目成员能看，非成员一律 404。

GET /api/projects/{code}/plan/workpage                       D5 + D7 一个工作页：章节知识可写点、只放待你处理、路线图概要
GET /api/projects/{code}/plan/sections/{dcode}/{seq}/writable 起草前再取一次该章可写状态（现算；勉强只出骨架）
（#1204 下线 GET plan/roadmap：路线图出图数据已随 GET plan 工作页的 roadmap 字段给出）
GET /api/projects/{code}/plan/export.docx                    D5 + D7 合成一份 Word
GET /api/projects/{code}/plan/review.pptx                    评审 PPT（复用中期汇报抽页版式；与工作台同一份幻灯）
评审 PPT 工作台（六期 A246，总成 v3.5 5.14.2；规则见 app/project/review_deck.py）：
GET  /api/projects/{code}/plan/review-deck                   前三份就绪情况、幻灯（来源、改字、批注、需更新）、审级、母版
PUT  /api/projects/{code}/plan/review-deck/slides/{key}      幻灯文字改 {title, points, notes, version}（新版本）
POST /api/projects/{code}/plan/review-deck/slides/{key}/comments  批注 {text}
POST /api/projects/{code}/plan/review-deck/slides/{key}/stale     需更新处理 {action: use_source / ignore}
⑰ 方案评审回流（六期 A117，借 A103 会议表 kind review；规则见 app/project/plan_review.py）：
GET  /api/projects/{code}/plan/review-return                 最近一次回流（含意见）、评审意见处理表、设计 → 验收关口
POST /api/projects/{code}/plan/review-return                 建回流，未确认的直接返回它
POST /api/projects/{code}/plan/review-return/opinions        录入一条评审意见 {text, target}（严格保护不收原文）
POST /api/projects/{code}/plan/review-return/items/{iid}     处理：accept / change_order / rework（路线图措施 accept 带
                                                             start_month、months）
GET  /api/projects/{code}/plan/review-return/preview         确认前影响预览：下游刷新、重排后的甘特、资源与依赖冲突
POST /api/projects/{code}/plan/review-return/confirm         项目经理确认并刷新（其他成员 403）
GET  /api/projects/{code}/plan/timeline/table                  六期 A245 路线图表格（按季度）、冲突标红、节奏模板默认值
POST /api/projects/{code}/plan/timeline/table                  行内改（只改给出的字段；冲突 422 不落库）
POST /api/projects/{code}/plan/timeline/schedule               程序排程：accept=false 出原 / 新对照，accept=true 写回 D7
POST /api/projects/{code}/plan/timeline/restore                恢复 Agent 起草版
规则见 app/project/plan_d5d7.py、app/project/roadmap_table.py。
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
from ..project import client_files, export, export_pptx
from ..project import plan_d5d7 as svc
from ..project import plan_review as review
from ..project import review_deck as deck
from ..project import roadmap_table as rmt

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
    resp = _file(r, p.code, "plan-review.pptx", export_pptx.MIME)
    resp.headers.update(client_files.register(db, user, p, "plan_review", r.data, export_id=r.export_id))
    return resp


# ---- 评审 PPT 工作台（六期 A246） ----

class SlideIn(BaseModel):
    title: str = Field(max_length=200)
    points: list[str] = Field(default_factory=list, max_length=deck.MAX_POINTS * 2)
    notes: str = Field(default="", max_length=deck.MAX_NOTES * 2)
    version: int = Field(ge=0)


class SlideCommentIn(BaseModel):
    text: str = Field(max_length=deck.MAX_COMMENT * 2)


class SlideStaleIn(BaseModel):
    action: str = Field(max_length=16)


def _deck(fn, *args) -> dict:
    try:
        return fn(*args)
    except deck.DeckError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/plan/review-deck")
def review_deck(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return deck.view(db, project_for_member(db, code, user))


@router.put("/{code}/plan/review-deck/slides/{key}")
def review_slide_edit(code: str, key: str, body: SlideIn, db: Session = Depends(get_db),
                      user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return _deck(deck.edit, db, user, p, key, body.title, body.points, body.notes, body.version)


@router.post("/{code}/plan/review-deck/slides/{key}/comments")
def review_slide_comment(code: str, key: str, body: SlideCommentIn, db: Session = Depends(get_db),
                         user: User = Depends(current_user)) -> dict:
    return _deck(deck.comment, db, user, project_for_member(db, code, user), key, body.text)


@router.post("/{code}/plan/review-deck/slides/{key}/stale")
def review_slide_stale(code: str, key: str, body: SlideStaleIn, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    return _deck(deck.resolve_stale, db, user, project_for_member(db, code, user), key, body.action)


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


# ---- 六期 A245：路线图表格编辑 + 甘特预览 + 程序排程 ----

class RoadmapEdit(BaseModel):
    id: str = Field(min_length=1, max_length=16)
    phase: str | None = Field(default=None, max_length=8)
    start_q: int | None = Field(default=None, ge=1, le=rmt.QUARTERS)
    quarters: int | None = Field(default=None, ge=1, le=rmt.QUARTERS)
    depends: list[str] | None = Field(default=None, max_length=20)
    owner: str | None = Field(default=None, min_length=1, max_length=100)
    gaps: list[str] | None = Field(default=None, max_length=50)
    tradeoff: str | None = Field(default=None, max_length=32)
    priority: str | None = Field(default=None, pattern="^(高|中|低)$")


class RoadmapSave(BaseModel):
    edits: list[RoadmapEdit] = Field(min_length=1, max_length=300)


class RoadmapSchedule(BaseModel):
    template: str = Field(max_length=16)
    budget_years: int = Field(default=3, ge=1, le=3)
    capacity: int = Field(default=0, ge=0, le=50)
    deadline_q: int = Field(default=0, ge=0, le=rmt.QUARTERS)
    accept: bool = False


@router.get("/{code}/plan/timeline/table")
def roadmap_table(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return rmt.table(db, project_for_member(db, code, user))


@router.post("/{code}/plan/timeline/table")
def roadmap_save(code: str, body: RoadmapSave, db: Session = Depends(get_db),
                 user: User = Depends(current_user)) -> dict:
    edits = [e.model_dump(exclude_none=True) for e in body.edits]
    return rmt.save(db, user, project_for_member(db, code, user), edits)


@router.post("/{code}/plan/timeline/schedule")
def roadmap_schedule(code: str, body: RoadmapSchedule, db: Session = Depends(get_db),
                     user: User = Depends(current_user)) -> dict:
    return rmt.schedule(db, user, project_for_member(db, code, user), body.template, body.budget_years,
                        body.capacity, body.deadline_q, body.accept)


@router.post("/{code}/plan/timeline/restore")
def roadmap_restore(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return rmt.restore(db, user, project_for_member(db, code, user))
