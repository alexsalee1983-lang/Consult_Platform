"""五期 A22：写稿助手 v3——评审意见挂原文。要求业务角色；只有项目成员能用，非成员一律 404。

GET  /api/projects/{code}/deliverables/{dcode}/comments?seq=N        本交付件（或某章）的评审意见、专家驳回、客户批注，按章、段排序
POST /api/projects/{code}/deliverables/{dcode}/comments/{key}        处理一条意见：{"decision": "adopt" | "decline", "reason": "…"}

规则见 app/project/comments.py。
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import Deliverable, Project, User
from ..project import comments as svc
from ..project import deliverables as dsvc

router = APIRouter(prefix="/api/projects", tags=["comments"], dependencies=[Depends(require_business)])


class DisposeIn(BaseModel):
    decision: str = Field(max_length=16)
    reason: str = Field(default="", max_length=2000)


def _load(db: Session, code: str, dcode: str, user: User) -> tuple[Project, Deliverable]:
    p = project_for_member(db, code, user)
    try:
        return p, dsvc.require_deliverable(db, p, dcode)
    except dsvc.DeliverableError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/deliverables/{dcode}/comments")
def list_comments(code: str, dcode: str, seq: int | None = None, db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    return svc.listing(db, p, d, seq)


@router.post("/{code}/deliverables/{dcode}/comments/{key}")
def dispose_comment(code: str, dcode: str, key: str, body: DisposeIn, db: Session = Depends(get_db),
                    user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    try:
        return svc.dispose(db, user, p, d, key, body.decision, body.reason)
    except svc.CommentError as e:
        raise HTTPException(e.status, e.detail) from e
