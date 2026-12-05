"""就绪度看板（三期 F2②）：GET /api/kb/readiness?days=90，五期 A52 起并入知识健康，所有业务角色只读。

只返回章节编号与标题、知识 key、条目类型和计数，不含条目正文；口径见 app/kb/readiness.py。
五期 B55：GET /api/kb/health-dims，近期可写率 + 产品 × 12 个统一控制域三维格子（口径见 app/kb/health_dims.py），
权限同 /api/kb/readiness（业务角色只读；左栏只给负责人、知识管理员、项目负责人由界面 A64 控制）。
六期 B56：health-dims 加可选 date / snapshot 读每日快照（无快照 404），现算结果带最近快照编号 snapshot_id；
GET /api/kb/health-dims/trend 读快照出趋势（口径见 app/kb/health_snapshot.py）。
六期 B70（知识健康口径 v3.3 唯一口径，app/kb/reconcile.py）：GET /api/kb/health/overview、/api/kb/health/cell，
只给知识管理员、知识专家（产品专家）、项目负责人（docs/知识中心开发计划v3.3.md 第四节）；只返回编号、计数与状态。
"""
from collections.abc import Callable
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db, utcnow
from ..core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD, require_any, require_business
from ..kb import demand_discovery, health_dims, sign_calibration, health_snapshot, readiness, reconcile
from ..models import User
from ..services import guard, indicators_v4

router = APIRouter(prefix="/api/kb", tags=["kb"], dependencies=[Depends(require_business)])


@router.get("/readiness")
def get_readiness(days: int = Query(90, ge=1, le=366), db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    end = utcnow()
    m = readiness.matrix(db)
    return {"days": days, **m, "grids": indicators_v4.readiness_grids(m["evalsets"]),   # 四期 F2③ 四格就绪度与目标
            "experts": readiness.expert_metrics(db, end - timedelta(days=days), end)}


@router.get("/health-dims")
def get_health_dims(day: date | None = Query(None, alias="date"), snapshot: int | None = Query(None, ge=1),
                    db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    if day is None and snapshot is None:
        return {**health_dims.overview(db), "snapshot_id": health_snapshot.latest_id(db)}
    snap = health_snapshot.get(db, day=day, snap_id=snapshot)
    if snap is None:
        raise HTTPException(404, "该日期没有知识健康快照")
    return health_snapshot.as_overview(snap)


@router.get("/health-dims/trend")
def get_health_trend(days: int = Query(30, ge=1, le=366), end: date | None = None, product: str | None = None,
                     domain: str | None = None, db: Session = Depends(get_db),
                     user: User = Depends(current_user)) -> dict:
    return health_snapshot.trend(db, days=days, end=end, product=product, domain=domain)


_V33 = [Depends(require_any(KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD))]


@router.get("/health/overview", dependencies=_V33)
def get_health_overview(product: str | None = Query(None, max_length=16), industry: str | None = Query(None, max_length=32),
                        region: str | None = Query(None, max_length=16), db: Session = Depends(get_db)) -> dict:
    return reconcile.overview(db, product=product, industry=industry, region=region)


@router.get("/health/cell", dependencies=_V33)
def get_health_cell(product: str = Query(..., max_length=16), domain: str = Query(..., max_length=32),
                    industry: str | None = Query(None, max_length=32), region: str | None = Query(None, max_length=16),
                    db: Session = Depends(get_db)) -> dict:
    out = reconcile.cell(db, product, domain, industry=industry, region=region)
    if out is None:
        raise HTTPException(404, "没有这个产品")
    return out


# ---- 六期 B72：需求发现与防刷绿（app/kb/demand_discovery.py）：知识管理员、知识专家看；只有知识专家能处理 ----
_KB = [Depends(require_any(KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT))]


class ProposalIn(BaseModel):
    decision: str = Field(max_length=16)


class ChangeIn(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


def _run(fn: Callable[[], dict]) -> dict:
    try:
        return fn()
    except demand_discovery.DiscoveryError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/health/discovery", dependencies=_KB)
def get_discovery(db: Session = Depends(get_db)) -> dict:
    return demand_discovery.listing(db)


@router.post("/health/discovery/proposals/{ref_id}", dependencies=[Depends(require_any(KNOWLEDGE_EXPERT))])
def decide_proposal(ref_id: int, body: ProposalIn, db: Session = Depends(get_db),
                    user: User = Depends(current_user)) -> dict:
    return _run(lambda: demand_discovery.decide_proposal(db, user, ref_id, body.decision))


@router.post("/health/discovery/changes/{ref_id}/approve", dependencies=[Depends(require_any(KNOWLEDGE_EXPERT))])
def approve_change(ref_id: int, body: ChangeIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)) -> dict:
    if guard.check(body.reason).blocked:              # 理由只记长度，但仍不收机密级内容
        raise HTTPException(422, "理由含机密级内容，请改写")
    return _run(lambda: demand_discovery.approve_change(db, user, ref_id, body.reason))


# ---- 六期 B73：签字交付件校准（app/kb/sign_calibration.py）：知识管理员、知识专家看；只有知识专家能处理 ----
@router.get("/health/calibration", dependencies=_KB)
def get_calibration(db: Session = Depends(get_db)) -> dict:
    return sign_calibration.listing(db)


@router.post("/health/calibration/{ref_id}", dependencies=[Depends(require_any(KNOWLEDGE_EXPERT))])
def decide_calibration(ref_id: int, body: ProposalIn, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    return _run(lambda: sign_calibration.decide(db, user, ref_id, body.decision))
