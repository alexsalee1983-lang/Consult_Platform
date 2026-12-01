"""五期 B45：公司知识缺口的萃取题、征集卡（规则见 app/kb/gap_plan.py）。业务角色可调，只有被派的人能处理。

POST /api/kb/gaps/{gap_id}/pass   我不熟，转给下一位做过同类项目的人（不是派给本人的 404）
回答走投料箱（/kb/intake），槽位补齐后缺口自动关闭，卡片随之消失。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import require_business
from ..kb import gap_plan
from ..models import User

router = APIRouter(prefix="/api/kb/gaps", tags=["kb"], dependencies=[Depends(require_business)])


@router.post("/{gap_id}/pass")
def pass_on(gap_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    try:
        return gap_plan.pass_on(db, user, gap_id)
    except gap_plan.GapPlanError as e:
        raise HTTPException(e.status, e.detail) from e
