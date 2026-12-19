"""项目总览（负责人 11-15 定方案 A）：业务负责人看全部项目的元数据，不必是成员。

GET /api/portfolio   只给业务负责人（其他角色 403）。每个项目只返回代号、产品、行业、档位、阶段、周次、项目经理、
                     成员数、交付件状态计数、保留期与删除状态、本人是否成员；不返回资料、纪要、交付件标题和正文、
                     确认卡、对话。进入驾驶舱仍按成员判断（非成员 404），见 app/core/permissions.py 规则 6。
                     单 1250（54-v4 PORT）：另给五维雷达（只有维度、灯、分值，不含说明文字）、下一关口、进度%、专家队列条数、
                     知识可写一行（只有计数与可写率，不含章名）；已删除项目不算。
GET /api/portfolio/team-load  团队负载（六期 #1152 D36），同样只给业务负责人，只返回人名和计数。
"""
from collections import Counter
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db, utcnow
from ..core.permissions import PROJECT_LEAD, PROJECT_MANAGER, require_business, roles_of
from ..models import KbReview, Project, ProjectDeletion, ProjectMember, User
from ..project import bulk, configs, depth, health5, practice, retention, stages
from ..schemas import PHASES

router = APIRouter(prefix="/api", tags=["portfolio"], dependencies=[Depends(require_business)])


class RadarAxis(BaseModel):
    axis: str
    light: str                            # ok / y / r / g
    score: int


class KbRow(BaseModel):
    product: str = ""
    defined: bool = False
    chapters: int = 0
    knowledge_blocked: int = 0
    client_missing: int = 0
    rate: float | None = None
    industry: str = ""
    region: str = ""
    cell: str = ""


class PortfolioItem(BaseModel):
    code: str
    product_name: str = ""
    industry: str
    tier: str
    phase_name: str = ""
    week: int
    total_weeks: int
    managers: list[str]
    member_count: int
    deliverables: dict[str, int]          # 状态 → 个数（not_started / drafting / review / signed）
    retention_state: str
    deletion_due_on: date | None = None
    deletion_status: str = ""             # 最近一条删除申请：pending / confirmed / done / cancelled；空 = 没有
    deleted: bool = False
    is_member: bool
    radar: list[RadarAxis] = []           # 单 1250：五维健康雷达（进度 / 范围 / 证据 / 客户 / 投入）
    next_gate: str = ""
    progress: int = 0                     # 主计划关口完成比例
    expert_queue: int = 0                 # 深度交付待知识专家审阅的交付件数（标准深度不走专家审阅）
    kb: KbRow | None = None


def _summary(db: Session, p: Project) -> dict:
    """单 1250：组合视图卡与知识可写情况行，只取 health5 的灯和计数（不含问题文字、章名）。"""
    h = health5.card(db, p)
    g = h["next_gate"]
    kb = h["kb"]
    deep = depth.get(db, p) == "deep"
    return {"radar": [RadarAxis(axis=x["axis"], light=x["light"], score=x["score"]) for x in h["lights"]],
            "next_gate": f"{g['stage']} {(g['predicted'] or '')[5:]}".strip() if g else "",
            "progress": h["progress"],
            "expert_queue": sum(d.status == "review" for d in p.deliverables) if deep else 0,
            "kb": KbRow(**{k: kb.get(k) for k in KbRow.model_fields})}


@router.get("/portfolio", response_model=list[PortfolioItem])
def portfolio(db: Session = Depends(get_db), user: User = Depends(current_user)):
    if PROJECT_LEAD not in roles_of(db, user.id):
        raise HTTPException(403, "项目总览只给业务负责人")
    projects = list(db.scalars(select(Project).where(practice.real()).order_by(Project.code)))   # 六期 #1251：练习项目不计入组合
    stages.prefetch_deliverables(db, projects)          # #1719：交付件一次取齐，不用 selectinload
    stages.prefetch_plan_sections(db, projects)          # A251：主计划只读 D1 正文，只取 D1 章节
    ids = [p.id for p in projects]
    members = bulk.group(db.execute(select(ProjectMember.project_id, ProjectMember.user_id, ProjectMember.project_role,
                                           User.display_name, User.username).join(User, User.id == ProjectMember.user_id)
                                    .where(ProjectMember.project_id.in_(ids))).all(), lambda r: r.project_id)
    latest: dict[int, str] = {}
    for pid, st in db.execute(select(ProjectDeletion.project_id, ProjectDeletion.status).order_by(ProjectDeletion.id)):
        latest[pid] = st
    configs.prefetch(db, ids)     # 六期 #1115：快照行一次取齐
    with bulk.scope(db, [p.id for p in projects if p.deleted_at is None]):   # 单 1250：健康卡各表一次取齐
        out = []
        for p in projects:
            mine = members.get(p.id, [])   # #1719：按项目分组，免逐项目扫全部成员行
            info = configs.info(db, p)
            out.append(PortfolioItem(
                code=p.code, product_name=info.get("product_name") or p.service, industry=p.industry, tier=p.tier,
                phase_name=PHASES[p.phase] if 0 <= p.phase < len(PHASES) else "", week=p.week, total_weeks=p.total_weeks,
                managers=[m.display_name or m.username for m in mine if m.project_role == PROJECT_MANAGER],
                member_count=len(mine), deliverables=dict(Counter(d.status for d in p.deliverables)),
                retention_state=retention.status(p).state, deletion_due_on=p.deletion_due_on,
                deletion_status=latest.get(p.id, ""), deleted=p.deleted_at is not None,
                is_member=any(m.user_id == user.id for m in mine),
                **(_summary(db, p) if p.deleted_at is None else {})))
    return out


# ---- 六期 #1152 D36：团队负载（我的项目页底部面板，54-v4；只给业务负责人） ----
# 平台没有按人人日记录，按平台内记录估算：进行中项目数 + 本周人工审阅知识条目数，界面标“以本人确认数为准”。
# 只返回人名和计数，不返回项目代号、知识正文、审阅意见。常值是估算基准，不是考核线。
NORMAL_PROJECTS = 3
NORMAL_REVIEWS = 3
_MACHINE_REVIEW_ROLES = ("agent", "platform")


class TeamLoadRow(BaseModel):
    name: str
    projects: int          # 参与的进行中项目数（已验收、已终止、已删除不算）
    managing: int          # 其中任项目经理的个数
    reviews: int           # 近 7 天人工审阅知识条目数（Agent、平台审核不算）
    pct: int               # 相对常值的负载，0～100
    over: bool             # 超过常值


class TeamLoad(BaseModel):
    rows: list[TeamLoadRow]
    normal: dict[str, int]


@router.get("/portfolio/team-load", response_model=TeamLoad)
def team_load(db: Session = Depends(get_db), user: User = Depends(current_user)):
    if PROJECT_LEAD not in roles_of(db, user.id):
        raise HTTPException(403, "团队负载只给业务负责人")
    users = {u.id: u for u in db.scalars(select(User).where(User.is_active.is_(True)))}
    projects: Counter[int] = Counter()
    managing: Counter[int] = Counter()
    for uid, role in db.execute(
            select(ProjectMember.user_id, ProjectMember.project_role).join(Project, Project.id == ProjectMember.project_id)
            .where(Project.deleted_at.is_(None), Project.accepted_on.is_(None), Project.terminated_on.is_(None), practice.real())):
        projects[uid] += 1
        managing[uid] += role == PROJECT_MANAGER
    since = utcnow() - timedelta(days=7)
    reviews = Counter(db.scalars(select(KbReview.reviewer).where(
        KbReview.created_at >= since, KbReview.review_role.not_in(_MACHINE_REVIEW_ROLES))))
    rows = []
    for u in users.values():
        np, nr = projects[u.id], reviews[u.username]
        if not (np or nr):
            continue
        ratio = max(np / NORMAL_PROJECTS, nr / NORMAL_REVIEWS)
        rows.append(TeamLoadRow(name=u.display_name or u.username, projects=np, managing=managing[u.id], reviews=nr,
                                pct=min(100, round(ratio * 100)), over=np > NORMAL_PROJECTS or nr > NORMAL_REVIEWS))
    rows.sort(key=lambda r: (-r.pct, r.name))
    return TeamLoad(rows=rows, normal={"projects": NORMAL_PROJECTS, "reviews": NORMAL_REVIEWS})
