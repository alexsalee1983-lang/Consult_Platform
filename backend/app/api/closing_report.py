"""六期 A118：⑱ D8 结项汇报。要求业务角色；只有项目成员能用，非成员 404。

GET  /api/projects/{code}/closing-report         汇报对象候选（启动会回流 C 类）、可取来源、默认时长与页数
POST /api/projects/{code}/closing-report/draft   按汇报对象、时长、回避话题取客户确认版要点，Agent 写结论与预判问答（不落库）
POST /api/projects/{code}/closing-report/write   人核过的结论与问答写入 D8 四章；导出 PPT 用 deliverables/D8/export?format=pptx
规则见 app/project/closing_report.py。
"""
from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import closing_report as svc
from ..project import deliverables as dsvc

router = APIRouter(prefix="/api/projects", tags=["closing-report"], dependencies=[Depends(require_business)])


class DraftIn(BaseModel):
    audience: str = Field(default="", max_length=200)
    minutes: int = Field(default=svc.DEFAULT_MINUTES, ge=5, le=180)
    avoid: list[str] = Field(default_factory=list, max_length=20)


class QaIn(BaseModel):
    q: str = Field(max_length=svc.MAX_TEXT)
    a: str = Field(default="", max_length=svc.MAX_TEXT)


class WriteIn(DraftIn):
    conclusion: str = Field(default="", max_length=svc.MAX_TEXT)
    qa: list[QaIn] = Field(default_factory=list, max_length=svc.MAX_QA)


def _raise(e: svc.ClosingError | dsvc.DeliverableError) -> NoReturn:
    raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/closing-report")
def closing_view(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.view(db, project_for_member(db, code, user))


@router.post("/{code}/closing-report/draft")
def closing_draft(code: str, body: DraftIn, db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.draft(db, user, p, body.audience, body.minutes, body.avoid)
    except svc.ClosingError as e:
        _raise(e)


@router.post("/{code}/closing-report/write")
def closing_write(code: str, body: WriteIn, db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.write(db, user, p, body.audience, body.minutes, body.avoid, body.conclusion,
                         [x.model_dump() for x in body.qa])
    except (svc.ClosingError, dsvc.DeliverableError) as e:
        _raise(e)
