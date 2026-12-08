"""客户会议回流（六期 A103）。要求业务角色；只有项目成员能看，非成员和别的项目的会议一律 404。

GET  /api/projects/{code}/meetings                              会议清单（不含确认项）
POST /api/projects/{code}/meetings                              建会（kind：kickoff），同类未确认的直接返回它
GET  /api/projects/{code}/meetings/{mid}                        会议与 A～G 确认项
POST /api/projects/{code}/meetings/{mid}/items/{iid}            逐项点选：confirm / change（带 value）/ pending
POST /api/projects/{code}/meetings/{mid}/minutes                导入会议纪要（multipart：file），Agent 预填待核对（202）
GET  /api/projects/{code}/meetings/{mid}/minutes                最近一次纪要预填的状态
GET  /api/projects/{code}/meetings/{mid}/preview                确认前影响预览（不落库）
POST /api/projects/{code}/meetings/{mid}/confirm                项目经理确认并刷新下游（其他成员 403）
GET  /api/projects/{code}/meeting-events?target=                回流刷新事件（主计划、通讯录、催收、问题清单、授权台账消费）
规则见 app/project/meetings.py。
"""
from typing import NoReturn

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import Meeting, Project, User
from ..project import evidence
from ..project import meetings as svc

router = APIRouter(prefix="/api/projects", tags=["meetings"], dependencies=[Depends(require_business)])


class OpenIn(BaseModel):
    kind: str = Field(default="kickoff", max_length=16)


class MarkIn(BaseModel):
    result: str = Field(max_length=16)
    value: str = Field(default="", max_length=svc.MAX_VALUE * 2)


class CorrectionIn(BaseModel):
    text: str = Field(max_length=svc.MAX_VALUE * 2)
    item_id: int | None = None


def _out(db: Session, p: Project, user: User, m: Meeting, with_items: bool = True) -> dict:
    """六期 F1：会议带 allowed_actions（confirm），非项目经理附原因。"""
    return {**svc.meeting_out(db, m, with_items), **svc.meeting_actions(m, svc.confirm_blocked(db, p, user))}


def _raise(e: svc.MeetingError) -> NoReturn:
    raise HTTPException(e.status, e.detail) from e


def _meeting(db: Session, code: str, mid: int, user: User) -> tuple[Project, Meeting]:
    p = project_for_member(db, code, user)
    m = svc.get_meeting(db, p, mid)
    if m is None:
        raise HTTPException(404, "会议不存在")
    return p, m


@router.get("/{code}/meetings")
def list_meetings(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {"items": [_out(db, p, user, m, with_items=False) for m in svc.list_meetings(db, p)]}


@router.post("/{code}/meetings")
def open_meeting(code: str, body: OpenIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return _out(db, p, user, svc.open_meeting(db, user, p, body.kind))
    except svc.MeetingError as e:
        _raise(e)


@router.get("/{code}/meetings/{mid}")
def meeting(code: str, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    return _out(db, p, user, m)


@router.post("/{code}/meetings/{mid}/items/{iid}")
def mark(code: str, mid: int, iid: int, body: MarkIn, db: Session = Depends(get_db),
         user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    try:
        return svc.item_out(svc.mark(db, user, p, m, iid, body.result, body.value))
    except svc.MeetingError as e:
        _raise(e)


@router.post("/{code}/meetings/{mid}/corrections", status_code=201)
def correct(code: str, mid: int, body: CorrectionIn, db: Session = Depends(get_db),
            user: User = Depends(current_user)) -> dict:
    """六期 A167：已开的会只读，纪要只能追加更正（项目成员）。"""
    p, m = _meeting(db, code, mid, user)
    try:
        return svc.item_out(svc.correct(db, user, p, m, body.text, body.item_id))
    except svc.MeetingError as e:
        _raise(e)


@router.post("/{code}/meetings/{mid}/minutes", status_code=202)
def import_minutes(code: str, mid: int, file: UploadFile | None = File(default=None),
                   db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)          # 先判成员（非成员 404），再看文件
    if file is None:
        raise HTTPException(422, "请选择会议纪要文件")
    data = file.file.read(evidence.NOTE_FILE_MAX + 1)
    try:
        job_id = svc.start_minutes(db, user, p, m, file.filename or "", data)
    except svc.MeetingError as e:
        _raise(e)
    return {"job_id": job_id, "status": "queued"}


@router.get("/{code}/meetings/{mid}/minutes")
def minutes_state(code: str, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    return svc.minutes_state(db, p, m)


@router.get("/{code}/meetings/{mid}/preview")
def preview(code: str, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    return svc.preview(db, p, m)


@router.post("/{code}/meetings/{mid}/confirm")
def confirm(code: str, mid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, m = _meeting(db, code, mid, user)
    try:
        return _out(db, p, user, svc.confirm(db, user, p, m), with_items=False)
    except svc.MeetingError as e:
        _raise(e)


@router.get("/{code}/meeting-events")
def events(code: str, target: str = "", db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {"items": svc.events(db, p, target[:16])}
