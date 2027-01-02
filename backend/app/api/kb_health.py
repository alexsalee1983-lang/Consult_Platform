"""知识健康接口。v3.3 第 4 波起旧就绪度（GET /api/kb/readiness）与三维健康度（/api/kb/health-dims、/trend）已下线，
只剩一个口径。
六期 B70（知识健康口径 v3.3 唯一口径，app/kb/reconcile.py）：GET /api/kb/health/overview、/api/kb/health/cell，
只返回编号、计数与状态。六期 A170（54-v4 可见性）：健康总览对全体业务角色只读，系统管理员、安全审计员仍 403（路由级 require_business）。
"""
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD, require_any, require_business, user_roles
from ..kb import backfill_list, baseline_review, demand_discovery, expert_signoff, golden_nominate, link_pool, month_plan, reconcile, revision_monthly, sign_calibration, trial_calibration
from ..models import User
from ..services import guard

router = APIRouter(prefix="/api/kb", tags=["kb"], dependencies=[Depends(require_business)])


_CELL_FULL = frozenset({KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD})
_V33 = [Depends(require_any(KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD))]


@router.get("/health/overview")
def get_health_overview(product: str | None = Query(None, max_length=16), industry: str | None = Query(None, max_length=32),
                        region: str | None = Query(None, max_length=16), db: Session = Depends(get_db)) -> dict:
    # issue 2617：同心三环第三环“本月补齐进度”取本月计划（与月度计划页签同一口径）
    return {**reconcile.overview(db, product=product, industry=industry, region=region), "month_progress": month_plan.progress(db)}


@router.get("/health/cell")
def get_health_cell(product: str = Query(..., max_length=16), domain: str = Query(..., max_length=32),
                    industry: str | None = Query(None, max_length=32), region: str | None = Query(None, max_length=16),
                    db: Session = Depends(get_db), roles: set[str] = Depends(user_roles)) -> dict:
    out = reconcile.cell(db, product, domain, industry=industry, region=region)
    if out is None:
        raise HTTPException(404, "没有这个产品")
    # #2236（总成 6.2 第 4 条）：完整格只给知识专家、知识管理员、业务负责人；顾问（含项目经理）只看状态和受影响章节
    return out if roles & _CELL_FULL else reconcile.cell_brief(out)


@router.get("/health/revision-monthly")
def get_revision_monthly(db: Session = Depends(get_db)) -> dict:
    """六期 B51：人改动回流学习月度汇总，只出主题键与计数；候选在“我的任务”里由知识专家认可。"""
    return revision_monthly.listing(db)


# ---- 六期 B72：需求发现与防刷绿（app/kb/demand_discovery.py）：知识管理员、知识专家看；只有知识专家能处理 ----
_KB = [Depends(require_any(KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT))]


class ProposalIn(BaseModel):
    decision: str = Field(max_length=16)


class TrialIn(BaseModel):
    """六期 A156：负责人审批抽屉，批准 / 驳回都写一句理由；理由只记长度。"""
    decision: str = Field(max_length=16)
    reason: str = Field(min_length=2, max_length=500)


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


class OntologyCheckIn(BaseModel):
    ok: bool


@router.post("/health/link-pool/checks/{checkpoint}", dependencies=[Depends(require_any(KNOWLEDGE_ADMIN))])
def check_ontology_change(checkpoint: str, body: OntologyCheckIn, db: Session = Depends(get_db),
                          user: User = Depends(current_user)) -> dict:
    """#1238：知识管理员核对专家认可的本体变更（编号与资质边界用语）；作者不能自审。"""
    try:
        return link_pool.check(db, user, checkpoint, body.ok)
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


# ---- 六期 B57：月度试写校准（app/kb/trial_calibration.py）：看同健康总览；规则变更待审卡只有业务负责人能批 ----
@router.get("/health/trial", dependencies=_V33)
def get_trial_calibration(db: Session = Depends(get_db)) -> dict:
    return trial_calibration.listing(db)


@router.post("/health/trial/{ref_id}", dependencies=[Depends(require_any(PROJECT_LEAD))])
def decide_trial_calibration(ref_id: int, body: TrialIn, db: Session = Depends(get_db),
                             user: User = Depends(current_user)) -> dict:
    if guard.check(body.reason).blocked:
        raise HTTPException(422, "理由含机密级内容，请改写")
    return _run(lambda: trial_calibration.decide(db, user, ref_id, body.decision, body.reason))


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
    return _signoff(lambda: expert_signoff.review_domains(db, user, items, experts=_experts(db)))


# ---- 六期 B85（#1539）：专家认可后补清单（app/kb/backfill_list.py）：知识管理员、知识专家只读 ----
@router.get("/backfill", dependencies=_KB)
def get_backfill(db: Session = Depends(get_db)) -> dict:
    return backfill_list.listing(db)


# ---- 六期 C8（#2157）：产品基线差异审阅卡（app/kb/baseline_review.py）：知识管理员、知识专家看，知识专家认可 / 退回 ----
class BaselineReviewIn(BaseModel):
    decision: str = Field(pattern="^(accept|return)$")
    reason: str = Field("", max_length=500)


@router.get("/baseline-review", dependencies=_KB)
def get_baseline_review(db: Session = Depends(get_db)) -> dict:
    return {"cards": baseline_review.cards(db)}


@router.post("/baseline-review/{version_id}", dependencies=[Depends(require_any(KNOWLEDGE_EXPERT))])
def decide_baseline_review(version_id: int, body: BaselineReviewIn, db: Session = Depends(get_db),
                           user: User = Depends(current_user)) -> dict:
    if body.reason and guard.check(body.reason).blocked:
        raise HTTPException(422, "理由含机密级内容，请改写")
    try:
        return baseline_review.decide(db, user, version_id, body.decision, body.reason)
    except baseline_review.ReviewError as e:
        raise HTTPException(e.status, e.message) from e


# ---- 六期 B61：黄金样例自动提名（app/kb/golden_nominate.py）：知识管理员、知识专家看；只有知识专家能认可 ----
@router.get("/health/golden", dependencies=_KB)
def get_golden(db: Session = Depends(get_db)) -> dict:
    return golden_nominate.listing(db)


@router.post("/health/golden/{ref_id}", dependencies=[Depends(require_any(KNOWLEDGE_EXPERT))])
def decide_golden(ref_id: int, body: ProposalIn, db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    return _run(lambda: golden_nominate.decide(db, user, ref_id, body.decision))


# ---- 六期 B50：每月知识建设计划（app/kb/month_plan.py）：业务角色只读；只有知识管理员能调优先级，须写一句理由 ----
class PriorityIn(BaseModel):
    gap_id: int
    rank: int = Field(ge=1, le=10000)
    reason: str = Field(min_length=2, max_length=500)


@router.get("/health/month-plan")
def get_month_plan(db: Session = Depends(get_db), roles: set[str] = Depends(user_roles)) -> dict:
    return month_plan.view(db, can_adjust=KNOWLEDGE_ADMIN in roles)


@router.get("/health/month-plan/outcome")
def get_month_plan_outcome(month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"), db: Session = Depends(get_db)) -> dict:
    """给 B73：某月计划完成情况（只给数值与编号）。"""
    return month_plan.outcome(db, month or month_plan.today().strftime("%Y-%m"))


@router.post("/health/month-plan/priority", dependencies=[Depends(require_any(KNOWLEDGE_ADMIN))])
def adjust_month_plan(body: PriorityIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    if guard.check(body.reason).blocked:              # 理由只记长度，但仍不收机密级内容
        raise HTTPException(422, "理由含机密级内容，请改写")
    try:
        return month_plan.priority(db, user, body.gap_id, body.rank, body.reason)
    except month_plan.MonthPlanError as e:
        raise HTTPException(e.status, e.detail) from e
