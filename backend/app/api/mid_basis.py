"""中期材料右栏“依据”（六期 A243，总成 v3.5 5.13.5、5.15.3）。

GET /api/projects/{code}/mid-basis    项目级问卷 / 访谈 / 观察汇总（按检查点），事实清单每条的来源
只读聚合、免审；非项目成员 404。规则在 app/project/mid_basis.py。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import mid_basis

router = APIRouter(prefix="/api/projects", tags=["mid-basis"], dependencies=[Depends(require_business)])


@router.get("/{code}/mid-basis")
def get_mid_basis(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return mid_basis.build(db, project_for_member(db, code, user))
