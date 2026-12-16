"""六期 工序 v2 5.1：项目全景。要求业务角色；只有项目成员能看能填，非成员 404。

GET /api/projects/{code}/facts                         9 维度分组，含各维度已确认 / 待核 / 缺口数
PUT /api/projects/{code}/facts/{key}                   改一项（If-Match: 当前修订号，冲突 409；过机密级检测）
GET /api/projects/{code}/facts/{key}/revisions         修订记录（新的在前）
规则见 app/project/facts.py。
"""
from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import facts as svc

router = APIRouter(prefix="/api/projects", tags=["facts"], dependencies=[Depends(require_business)])


class FactIn(BaseModel):
    value: str | None = Field(default=None, max_length=svc.MAX_VALUE + 100)
    status: str | None = Field(default=None, max_length=16)
    source_type: str | None = Field(default=None, max_length=16)
    source_ref: str = Field(default="", max_length=200)
    active: bool | None = None


@router.get("/{code}/facts")
def get_facts(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.view(db, project_for_member(db, code, user))


@router.put("/{code}/facts/{key}")
def put_fact(code: str, key: str, body: FactIn, if_match: str | None = Header(default=None),
             db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return svc.save(db, user, p, key, if_match, body.value, body.status, body.source_type, body.source_ref, body.active)


@router.get("/{code}/facts/{key}/revisions")
def get_revisions(code: str, key: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> list:
    return svc.revisions(db, project_for_member(db, code, user), key)
