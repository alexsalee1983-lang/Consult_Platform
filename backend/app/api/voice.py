"""项目口径接口（六期 A223，#1522）：客户意见、敏感措辞的增删改与审阅栏比对。

GET    /api/projects/{code}/voice                               口径列表
POST   /api/projects/{code}/voice                               新增（kind、text、hint）
PUT    /api/projects/{code}/voice/{tid}                         改内容与说明
DELETE /api/projects/{code}/voice/{tid}                         删除
GET    /api/projects/{code}/deliverables/{dcode}/voice-check    审阅栏：段落命中敏感措辞或与客户意见冲突（程序比对）
非项目成员 404；规则在 app/project/voice.py。
"""
from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import deliverables, voice

router = APIRouter(prefix="/api/projects", tags=["voice"], dependencies=[Depends(require_business)])


class VoiceIn(BaseModel):
    kind: str = Field(max_length=16)
    text: str = Field(max_length=200)
    hint: str = Field(default="", max_length=200)


class VoiceEdit(BaseModel):
    text: str = Field(max_length=200)
    hint: str = Field(default="", max_length=200)


def _err(e: voice.VoiceError) -> HTTPException:
    return HTTPException(e.status, e.message)


@router.get("/{code}/voice")
def list_voice(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {"items": [voice.out(t) for t in voice.rows(db, p)], "kinds": voice.KINDS}


@router.post("/{code}/voice", status_code=201)
def add_voice(code: str, body: VoiceIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        t = voice.add(db, user, p, body.kind, body.text, body.hint)
    except voice.VoiceError as e:
        raise _err(e) from e
    db.commit()
    return voice.out(t)


@router.put("/{code}/voice/{tid}")
def edit_voice(code: str, tid: int, body: VoiceEdit, db: Session = Depends(get_db),
               user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        t = voice.update(db, user, p, tid, body.text, body.hint)
    except voice.VoiceError as e:
        raise _err(e) from e
    db.commit()
    return voice.out(t)


@router.delete("/{code}/voice/{tid}", status_code=204)
def delete_voice(code: str, tid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> None:
    p = project_for_member(db, code, user)
    try:
        voice.remove(db, user, p, tid)
    except voice.VoiceError as e:
        raise _err(e) from e
    db.commit()


@router.get("/{code}/deliverables/{dcode}/voice-check")
def voice_check(code: str, dcode: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    d = deliverables.get_deliverable(db, p, dcode)
    if d is None:
        raise HTTPException(404, "交付件不存在")
    return {"hits": [asdict(h) for h in voice.check(db, p, d)]}
