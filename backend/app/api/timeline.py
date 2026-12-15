"""六期 A197（#1441）：项目与对象“动态”时间线 GET /api/projects/{code}/timeline。

规则只在 app/project/timeline.py；权限同项目可见性：业务角色可用，非项目成员 404。
deliverable 给交付件编号时只出该对象的动态；before 取上一页的 next_before 往更早翻。
"""
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import timeline as svc

router = APIRouter(prefix="/api/projects", tags=["timeline"], dependencies=[Depends(require_business)])


@router.get("/{code}/timeline")
def project_timeline(code: str, deliverable: str = "", before: int | None = Query(None, ge=1),
                     limit: int = Query(30, ge=1, le=svc.MAX_LIMIT),
                     db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    if deliverable and not re.fullmatch(r"[A-Za-z0-9]+", deliverable):
        raise HTTPException(422, "交付件编号不对")
    return svc.timeline(db, p.code, obj=deliverable, before=before, limit=limit)
