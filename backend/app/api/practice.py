"""六期 #1251 练习项目：GET /api/practice 我的练习项目与 8 步引导；POST /api/practice/reset 建立或重置到“中期汇报前”。
只要业务角色；每人只看得到自己的一份（代号 PRACTICE-<用户编号>），规则见 app/project/practice.py。"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import require_business
from ..models import User
from ..project import practice

router = APIRouter(prefix="/api", tags=["practice"], dependencies=[Depends(require_business)])


@router.get("/practice")
def get_practice(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return practice.state(db, user)


@router.post("/practice/reset")
def reset_practice(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    try:
        practice.reset(db, user)
    except practice.PracticeError as e:
        raise HTTPException(e.status, str(e)) from None
    return practice.state(db, user)
