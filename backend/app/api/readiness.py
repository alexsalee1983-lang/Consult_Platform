"""知识健康接口。v3.3 第 4 波起旧就绪度（GET /api/kb/readiness）与三维健康度（/api/kb/health-dims、/trend）已下线，
只剩一个口径。
六期 B70（知识健康口径 v3.3 唯一口径，app/kb/reconcile.py）：GET /api/kb/health/overview、/api/kb/health/cell，
只给知识管理员、知识专家（产品专家）、项目负责人（docs/知识中心开发计划v3.3.md 第四节）；只返回编号、计数与状态。
"""
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD, require_any, require_business
from ..kb import demand_discovery, expert_signoff, golden_nominate, link_pool, reconcile, sign_calibration, trial_calibration
from ..models import User
from ..services import guard

router = APIRouter(prefix="/api/kb", tags=["kb"], dependencies=[Depends(require_business)])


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


# ---- 六期 B64：待挂载池汇总与本体变更卡（app/kb/link_pool.py）：知识管理员、知识专家看；只有知识专家能认可 ----
class OntologyIn(BaseModel):
    decision: str = Field(max_length=16)
    objective: str = Field("", max_length=500)


@router.get("/health/link-pool", dependencies=_KB)
def get_link_pool(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return link_pool.listing(db, user)


class PoolLinkIn(BaseModel):
    control_ids: list[str] = Field(default_factory=list, max_length=10)


@router.post("/health/link-pool/items/{version_id}", dependencies=_KB)
def link_pool_item(version_id: int, body: PoolLinkIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)) -> dict:
    """#911：待挂载池逐条确认挂哪个控制项（知识管理员、知识专家）。"""
    try:
        return link_pool.link(db, user, version_id, body.control_ids)
    except link_pool.PoolError as e:
        raise HTTPException(e.status, e.detail) from e


@router.post("/health/link-pool/cards/{ref_id}", dependencies=[Depends(require_any(KNOWLEDGE_EXPERT))])
def decide_ontology_change(ref_id: int, body: OntologyIn, db: Session = Depends(get_db),
                           user: User = Depends(current_user)) -> dict:
    if body.objective and guard.check(body.objective).blocked:
        raise HTTPException(422, "检查点目标含机密级内容，请改写")
    try:
        return link_pool.decide(db, user, ref_id, body.decision, body.objective)
    except link_pool.PoolError as e:
        raise HTTPException(e.status, e.detail) from e


# ---- 六期 B73：签字交付件校准（app/kb/sign_calibration.py）：知识管理员、知识专家看；只有知识专家能处理 ----
@router.get("/health/calibration", dependencies=_KB)
def get_calibration(db: Session = Depends(get_db)) -> dict:
    return sign_calibration.listing(db)


@router.post("/health/calibration/{ref_id}", dependencies=[Depends(require_any(KNOWLEDGE_EXPERT))])
def decide_calibration(ref_id: int, body: ProposalIn, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    return _run(lambda: sign_calibration.decide(db, user, ref_id, body.decision))


# ---- 六期 B57：月度试写校准（app/kb/trial_calibration.py）：看同健康总览；规则变更待审卡只有咨询业务负责人能批 ----
@router.get("/health/trial", dependencies=_V33)
def get_trial_calibration(db: Session = Depends(get_db)) -> dict:
    return trial_calibration.listing(db)


@router.post("/health/trial/{ref_id}", dependencies=[Depends(require_any(PROJECT_LEAD))])
def decide_trial_calibration(ref_id: int, body: ProposalIn, db: Session = Depends(get_db),
                             user: User = Depends(current_user)) -> dict:
    return _run(lambda: trial_calibration.decide(db, user, ref_id, body.decision))


# ---- #857：槽位认可、12 统一域复核（app/kb/expert_signoff.py）：知识管理员、知识专家看；只有知识专家能下结论 ----
class SlotItemIn(BaseModel):
    id: str = Field(max_length=64)
    decision: str = Field(max_length=16)
    need: int | None = None
    required: bool | None = None
    query: str | None = Field(None, max_length=400)
    note: str | None = Field(None, max_length=1000)


class SlotSignIn(BaseModel):
    items: list[SlotItemIn] = Field(max_length=200)


class DomainItemIn(BaseModel):
    key: str = Field(max_length=16)
    decision: str = Field(max_length=16)
    name: str | None = Field(None, max_length=64)
    note: str | None = Field(None, max_length=1000)


class DomainReviewIn(BaseModel):
    items: list[DomainItemIn] = Field(max_length=50)


def _signoff(fn: Callable[[], dict]) -> dict:
    try:
        return fn()
    except expert_signoff.SignoffError as e:
        raise HTTPException(e.status, e.detail) from e


def _experts(db: Session) -> list[str]:
    from ..project.my_tasks import holders

    return holders(db, KNOWLEDGE_EXPERT)


@router.get("/signoff", dependencies=_KB)
def get_signoff(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return expert_signoff.listing(db, user, _experts(db))


@router.post("/signoff/cards/{ref_id}", dependencies=[Depends(require_any(KNOWLEDGE_EXPERT))])
def sign_slots(ref_id: int, body: SlotSignIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    items = [x.model_dump(exclude_none=True) for x in body.items]
    return _signoff(lambda: expert_signoff.sign_slots(db, user, ref_id, items))


@router.post("/signoff/domains", dependencies=[Depends(require_any(KNOWLEDGE_EXPERT))])
def review_domains(body: DomainReviewIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    items = [x.model_dump(exclude_none=True) for x in body.items]
    return _signoff(lambda: expert_signoff.review_domains(db, user, items))


# ---- 六期 B61：黄金样例自动提名（app/kb/golden_nominate.py）：知识管理员、知识专家看；只有知识专家能认可 ----
@router.get("/health/golden", dependencies=_KB)
def get_golden(db: Session = Depends(get_db)) -> dict:
    return golden_nominate.listing(db)


@router.post("/health/golden/{ref_id}", dependencies=[Depends(require_any(KNOWLEDGE_EXPERT))])
def decide_golden(ref_id: int, body: ProposalIn, db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    return _run(lambda: golden_nominate.decide(db, user, ref_id, body.decision))
