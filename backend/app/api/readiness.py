"""就绪度看板（三期 F2②）：GET /api/kb/readiness?days=90，五期 A52 起并入知识健康，所有业务角色只读。

只返回章节编号与标题、知识 key、条目类型和计数，不含条目正文；口径见 app/kb/readiness.py。
五期 B55：GET /api/kb/health-dims，近期可写率 + 产品 × 12 个统一控制域三维格子（口径见 app/kb/health_dims.py），
权限同 /api/kb/readiness（业务角色只读；左栏只给负责人、知识管理员、项目负责人由界面 A64 控制）。
"""
from datetime import timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db, utcnow
from ..core.permissions import require_business
from ..kb import health_dims, readiness
from ..models import User
from ..services import indicators_v4

router = APIRouter(prefix="/api/kb", tags=["kb"], dependencies=[Depends(require_business)])


@router.get("/readiness")
def get_readiness(days: int = Query(90, ge=1, le=366), db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    end = utcnow()
    m = readiness.matrix(db)
    return {"days": days, **m, "grids": indicators_v4.readiness_grids(m["evalsets"]),   # 四期 F2③ 四格就绪度与目标
            "experts": readiness.expert_metrics(db, end - timedelta(days=days), end)}


@router.get("/health-dims")
def get_health_dims(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return health_dims.overview(db)
