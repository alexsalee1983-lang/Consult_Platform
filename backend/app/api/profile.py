"""项目画像与“只有你知道的”（五期 A56）。要求业务角色；只有项目成员能看能填，非成员 404。

GET /api/projects/{code}/profile?deliverable=D5   该交付件要人补的项（不带 deliverable = 立项页的项目画像）
PUT /api/projects/{code}/profile                  保存（过机密级检测；值改了，用到它的未签署章标“需更新”）
字段由产品配置 inputs.ask 声明，规则见 app/project/profile.py。
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import profile as svc

router = APIRouter(prefix="/api/projects", tags=["profile"], dependencies=[Depends(require_business)])


class ProfileIn(BaseModel):
    values: dict[str, str] = Field(max_length=40)


@router.get("/{code}/profile")
def get_profile(code: str, deliverable: str = "", db: Session = Depends(get_db),
                user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return svc.view(db, p, deliverable.strip().upper() or None)


@router.put("/{code}/profile")
def put_profile(code: str, body: ProfileIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.save(db, user, p, body.values)
    except svc.ProfileError as e:
        raise HTTPException(e.status, e.detail) from e
