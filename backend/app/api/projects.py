"""项目、待确认事项（确认卡）、项目成员。全部要求业务角色；项目数据只对项目成员可见，非成员一律 404。

确认卡（M3）：GET /api/confirmations 我参与的项目里待处理的卡；GET /api/projects/{code}/confirmations?status=
某项目的卡（open 待处理 / resolved 已处理 / all）；POST /api/confirmations/{id}/resolve 处理（选选项或写意见），
规则见 app/project/confirmations.py。
五期 A54：POST /api/projects/{code}/deliverables/{dcode}/cards/accept-recommended 本交付件待处理卡全部按推荐处理（按默认写法）。

立项（二期 A3）：GET /api/catalog/products 可选的产品和模块；POST /api/projects 业务负责人立项（选产品、勾模块、
定档、指定首位项目经理），规则见 app/project/configs.py。项目列表和详情带 product、modules、product_version。

保留期（M4 ①）：POST /api/projects/{code}/acceptance 项目经理登记验收日和保留月数；项目列表和详情带
retention_state、deletion_due_on、days_to_deletion，到期前 30 天显示提醒。规则见 app/project/retention.py。
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..core import clock
from ..core import allowed, audit
from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import (
    require_manager,
    BUSINESS_ROLES,
    KNOWLEDGE_ADMIN,
    KNOWLEDGE_EXPERT,
    PROJECT_LEAD,
    PROJECT_MANAGER,
    membership,
    project_for_member,
    require_business,
    roles_of,
)
from ..models import Confirmation, Deliverable, Project, ProjectMember, User
from ..project import ask_now, bulk, closeout, configs, field_matrix, freeze, key_persons, loops, multifile
from ..project import confirmations as conf_svc
from ..project import consistency, docs_export
from ..project import depth as depth_svc
from ..project import customizations as cust_svc
from ..project import client_meetings, health5, member_events, pm_line, practice, retention, stages
from ..project import quality as quality_svc
from ..project import runs as run_svc
from ..project import revise as revise_svc
from ..project import rework, tradeoffs
from ..schemas import PHASES, ConfirmationOut, ProjectDetail, ProjectOut, ResolveIn

router = APIRouter(prefix="/api", tags=["projects"], dependencies=[Depends(require_business)])


def _retention(data, p: Project):
    st = retention.status(p)
    data.retention_state, data.days_to_deletion = st.state, st.days_left
    return data


def _product(db: Session, data, p: Project):
    for k, v in configs.info(db, p).items():
        setattr(data, k, v)
    return data


def _dnum(code: str) -> int:
    return int(code[1:]) if code[1:].isdigit() else 0


def _out(db: Session, p: Project, cls=ProjectOut):
    data = cls.model_validate(p, from_attributes=True)
    data.phase_name = PHASES[p.phase] if 0 <= p.phase < len(PHASES) else ""
    data.org_type_name = configs.ORG_TYPES.get(p.org_type or "", "")
    _retention(data, p)
    _product(db, data, p)
    data.open_confirmations = sum(1 for c in p.confirmations if c.status == "open")
    return data


def _conf_out(c: Confirmation, db: Session | None = None, user: User | None = None) -> ConfirmationOut:
    o = ConfirmationOut.model_validate(c, from_attributes=True)
    o.project_code = c.project.code
    if db is not None and user is not None and c.status == "open":   # 六期 F1：卡的 owner 与当前用户
        acts = allowed.pack({"resolve": cust_svc.resolve_blocked(db, user, c)})
        o.allowed_actions, o.blocked_reason = acts["allowed_actions"], acts["blocked_reason"]
    return o


def _my_projects(user: User):
    return select(Project).join(ProjectMember, ProjectMember.project_id == Project.id) \
        .where(ProjectMember.user_id == user.id)


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.scalars(_my_projects(user).where(practice.real()).options(selectinload(Project.confirmations)).order_by(Project.code)).all()
    configs.prefetch(db, [p.id for p in rows])
    return [_out(db, p) for p in rows]


@router.get("/projects/health")
def projects_health(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict[str, dict]:
    """#1422：我的项目页各卡五灯与主要问题一次取齐（同 GET /projects/{code}/health，只含本人所在的未删除项目）；
    各表按 bulk.scope 一次取，免逐卡请求和 N+1。"""
    rows = db.scalars(_my_projects(user).where(practice.real(), Project.deleted_at.is_(None))
                      .options(selectinload(Project.deliverables)).order_by(Project.code)).all()
    stages.prefetch_plan_sections(db, rows)          # A251：主计划只读 D1 正文，只取 D1 章节
    configs.prefetch(db, [p.id for p in rows])
    today = clock.today()
    out: dict[str, dict] = {}
    with bulk.scope(db, [p.id for p in rows]):
        for p in rows:            # #2017：另给本周全部客户会（一项目一周两场都列），复用健康卡的主计划
            h, pl = health5.card_plan(db, p, today)
            h["week_meetings"] = [{"date": m["date"], "name": m["name"]}
                                  for m in pm_line.in_week(client_meetings.live(db, p, today, pl), today)]
            out[p.code] = h
    return out


@router.get("/projects/{code}", response_model=ProjectDetail)
def get_project(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user, selectinload(Project.deliverables).selectinload(Deliverable.sections),
                           selectinload(Project.confirmations))
    detail = ProjectDetail.model_validate(p, from_attributes=True)
    detail.phase_name = PHASES[p.phase] if 0 <= p.phase < len(PHASES) else ""
    detail.open_confirmations = sum(1 for c in p.confirmations if c.status == "open")
    detail.confirmations = [_conf_out(c, db, user) for c in p.confirmations if c.status == "open"]
    acts = allowed.pack({"manage": allowed.not_manager(db, p, user, "设置里的保留期、暂停与结项由本项目项目经理处理")})
    detail.allowed_actions, detail.blocked_reason = acts["allowed_actions"], acts["blocked_reason"]   # 六期 F1
    detail.deliverables = sorted(detail.deliverables, key=lambda d: _dnum(d.code))    # D10 排在 D9 后面
    drops = cust_svc.dropped(db, p)                                              # 五期 A57
    rows = {d.code: d for d in p.deliverables}
    who = docs_export.people(db, p)                                              # issue 2048
    for d in detail.deliverables:
        d.dropped = d.code in drops
        d.drafter, d.reviewer, d.signer = who[d.code]["drafter"], who[d.code]["reviewer"], who[d.code]["signer"]
        m = rows[d.code]
        d.stale = any(s.stale_reason for s in m.sections)                       # issue 1880（AC-docs-07）
        if quality_svc.resign_due(m):
            acts = allowed.pack({"resign": quality_svc.resign_blocked(db, p, user)})
            d.allowed_actions, d.blocked_reason = acts["allowed_actions"], acts["blocked_reason"]
    _product(db, detail, p)
    return _retention(detail, p)


class ProjectIn(BaseModel):
    code: str = Field(max_length=32)
    tier: str = Field(pattern="^(standard|strict)$")
    product: str = Field(max_length=8)
    modules: list[str] = Field(default=[], max_length=10)
    manager: str = Field(default="", max_length=64)     # 空 = 立项人本人
    industry: str = Field(min_length=1, max_length=32, pattern=r"\S")   # 网页立项必填（命令行 create-project 仍可选）
    weeks: int = 12
    org_type: str = Field(default="", max_length=16)   # 组织类型，可空（configs.ORG_TYPES）
    intake: bool = False          # 四期 A32 新立项三步（上传依据 → 核对要点卡 → 授权与成员）
    early_start: bool = False     # 合同未签，先行启动（须部门负责人确认）
    depth: str = Field(default="standard", pattern="^(standard|deep)$")   # 六期 #1128 咨询档位（标准 / 深度）
    predecessor: str = Field(default="", max_length=32)   # #1299 上一期项目代号（可空），只承接去标识结论


@router.get("/catalog/products")
def catalog_products(db: Session = Depends(get_db), user: User = Depends(current_user)) -> list[dict]:
    """立项可选的产品和模块（草稿产品 ready=false，只显示不能立项）。
    #2043：产品基线 candidate（待审候选计数句）只给业务负责人、知识管理员、知识专家，其余为空串。"""
    out = configs.options()
    reviewers = {PROJECT_LEAD, KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT}
    return configs.with_candidates(out, configs.baseline_candidates(db) if roles_of(db, user.id) & reviewers else {})


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """业务负责人立项；首位项目经理默认是立项人本人。"""
    if PROJECT_LEAD not in roles_of(db, user.id):
        audit.record(db, actor=user.username, action="project.create", result="denied", reason="not_lead")
        raise HTTPException(403, "立项需要“业务负责人”角色")
    name = body.manager.strip() or user.username
    manager = db.scalar(select(User).where(User.username == name))
    try:
        p = configs.create(db, actor=user.username, code=body.code, tier=body.tier, manager=manager,
                           product=body.product, modules=body.modules, industry=body.industry, weeks=body.weeks,
                           org_type=body.org_type, intake=body.intake, early_start=body.early_start,
                           depth=body.depth, predecessor=body.predecessor, creator=user)
    except configs.CreateError as e:
        audit.record(db, actor=user.username, action="project.create", result="denied", status=e.status)
        raise HTTPException(e.status, str(e)) from None
    return _out(db, p)


@router.get("/projects/{code}/carryover")
def get_carryover(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """#1299：承接上一期项目的去标识结论（成员可看，非成员 404；不含原文和现场证据编号）。"""
    from ..project import carryover

    return carryover.view(db, user, project_for_member(db, code, user))


class DepthIn(BaseModel):
    depth: str = Field(max_length=16)
    reason: str = Field(default="", max_length=200)


@router.get("/projects/{code}/depth")
def get_depth(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 #1128：本项目咨询档位与档位对照条（成员可看）。"""
    p = project_for_member(db, code, user)
    out = depth_svc.view(db, p)
    return {**out, **allowed.pack({"change": allowed.not_manager(db, p, user, depth_svc.NOT_MANAGER)})}


@router.post("/projects/{code}/depth")
def change_depth(code: str, body: DepthIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 #1128：交付管理 › 变更 改咨询档位（本项目项目经理，写理由，留审计）。"""
    p = project_for_member(db, code, user)
    try:
        return depth_svc.change(db, user, p, body.depth, body.reason)
    except depth_svc.DepthError as e:
        raise HTTPException(e.status, e.detail) from None


class AcceptanceIn(BaseModel):
    accepted_on: date
    retention_months: int | None = None     # 五期 A78：不填取合同要点卡的保留期，认不出用默认 6 个月
    reason: str = Field(default="", max_length=200)   # 与要点卡不一致时的理由


@router.post("/projects/{code}/acceptance", response_model=ProjectOut)
def set_acceptance(code: str, body: AcceptanceIn, db: Session = Depends(get_db),
                   user: User = Depends(current_user)):
    """项目经理登记（或更正）验收日和保留期；规则见 app/project/retention.py。"""
    p = project_for_member(db, code, user, selectinload(Project.confirmations))
    try:
        retention.accept(db, user, p, body.accepted_on, body.retention_months, reason=body.reason)
    except retention.RetentionError as e:
        raise HTTPException(e.status, e.detail) from None
    return _out(db, p)


class TerminateIn(BaseModel):
    reason: str = Field(default="", max_length=200)   # 空原因在服务里判 422，非成员先得 404
    kind: str = Field(default="terminate", max_length=16)   # 四期 A42：terminate 终止 / early_close 提前结项


@router.get("/projects/{code}/closeout")
def get_closeout(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """四期 A31 ⑧结项清单：未签交付件、未关的卡、待复查的章；成员可看。"""
    p = project_for_member(db, code, user)
    out = closeout.checklist(db, p)
    out["revisit"]["can_edit"] = closeout._can_revisit(db, user, p)   # #1230：回访谁能登记
    return out


class RevisitIn(BaseModel):
    scores: dict[str, int] = Field(default_factory=dict)
    recommend: bool = False
    points: list[str] = Field(default_factory=list, max_length=6)


@router.post("/projects/{code}/closeout/revisit")
def post_revisit(code: str, body: RevisitIn, db: Session = Depends(get_db),
                 user: User = Depends(current_user)) -> dict:
    """#1230（D14）：客户回访固定 5 题，交付总监或项目经理登记；只存评分与固定要点，不存客户原文。"""
    p = project_for_member(db, code, user)
    try:
        return closeout.record_revisit(db, user, p, body.scores, body.recommend, body.points)
    except closeout.CloseoutError as e:
        raise HTTPException(e.status, e.detail) from e


class AcceptanceTickIn(BaseModel):
    item: str = Field(max_length=32)
    checked: bool = True


@router.post("/projects/{code}/closeout/acceptance")
def tick_acceptance(code: str, body: AcceptanceTickIn, db: Session = Depends(get_db),
                    user: User = Depends(current_user)) -> dict:
    """五期 A79：结项逐条对照合同验收标准（项目经理勾选；只记条目哈希）。"""
    p = project_for_member(db, code, user)
    try:
        return {"items": closeout.tick_acceptance(db, user, p, body.item, body.checked)}
    except closeout.CloseoutError as e:
        raise HTTPException(e.status, e.detail) from None


@router.post("/projects/{code}/terminate", response_model=ProjectOut)
def terminate_project(code: str, body: TerminateIn, db: Session = Depends(get_db),
                      user: User = Depends(current_user)):
    """四期 A31 ⑦项目终止：项目经理操作；停自动推进、关待办、保留期从终止日起算。"""
    p = project_for_member(db, code, user, selectinload(Project.confirmations))
    try:
        closeout.terminate(db, user, p, body.reason, kind=body.kind)
    except closeout.CloseoutError as e:
        raise HTTPException(e.status, e.detail) from None
    return _out(db, p)


class PauseIn(BaseModel):
    reason: str = Field(default="", max_length=200)


@router.post("/projects/{code}/pause", response_model=ProjectOut)
def pause_project(code: str, body: PauseIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """四期 A42 项目暂停：项目经理操作；冻结关口推进与提醒，恢复后照常。"""
    from ..project import client_docs

    p = project_for_member(db, code, user, selectinload(Project.confirmations))
    try:
        client_docs.pause(db, user, p, body.reason)
    except client_docs.ClientDocError as e:
        raise HTTPException(e.status, e.detail) from None
    return _out(db, p)


@router.post("/projects/{code}/resume", response_model=ProjectOut)
def resume_project(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """四期 A42 恢复暂停的项目（项目经理）。"""
    from ..project import client_docs

    p = project_for_member(db, code, user, selectinload(Project.confirmations))
    try:
        client_docs.resume(db, user, p)
    except client_docs.ClientDocError as e:
        raise HTTPException(e.status, e.detail) from None
    return _out(db, p)


class RetroItemIn(BaseModel):
    title: str = Field(default="", max_length=closeout.ITEM_TITLE_MAX)
    text: str = Field(default="", max_length=closeout.ITEM_TEXT_MAX)


class RetroSubmitIn(BaseModel):
    items: list[RetroItemIn] = Field(default_factory=list, max_length=closeout.ITEMS_MAX)
    note: str = Field(default="", max_length=closeout.NOTE_MAX * 2)   # 六期 A121 心得，去标识后再按 NOTE_MAX 卡


@router.post("/projects/{code}/retro/preview")
def retro_preview(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """四期 A38 结项复盘第 1 步：预览去标识结果（项目经理）。"""
    p = project_for_member(db, code, user)
    try:
        return closeout.preview(db, user, p)
    except closeout.CloseoutError as e:
        raise HTTPException(e.status, e.detail) from None


@router.post("/projects/{code}/retro/submit")
def retro_submit(code: str, body: RetroSubmitIn, db: Session = Depends(get_db),
                 user: User = Depends(current_user)) -> dict:
    """四期 A38 结项复盘第 2 步：预览后提交知识中心，经投料箱以项目沉淀投料（项目经理确认去标识）。"""
    p = project_for_member(db, code, user)
    try:
        out = closeout.submit(db, user, p, [i.model_dump() for i in body.items], body.note)
    except closeout.CloseoutError as e:
        raise HTTPException(e.status, e.detail) from None
    ask_now.on_closeout(db, user, p)           # 六期 B49：结项后落补经验卡进“我的任务”（不阻塞）
    return out


@router.post("/projects/{code}/retro/skip")
def retro_skip(code: str, body: TerminateIn, db: Session = Depends(get_db),
               user: User = Depends(current_user)) -> dict:
    """四期 A38：本项目无可沉淀，须写理由（项目经理）。"""
    p = project_for_member(db, code, user)
    try:
        return closeout.skip(db, user, p, body.reason)
    except closeout.CloseoutError as e:
        raise HTTPException(e.status, e.detail) from None


@router.get("/confirmations", response_model=list[ConfirmationOut])
def list_confirmations(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.scalars(select(Confirmation).join(ProjectMember, ProjectMember.project_id == Confirmation.project_id)
                      .where(Confirmation.status == "open", ProjectMember.user_id == user.id)
                      .options(selectinload(Confirmation.project)).order_by(Confirmation.id)).all()
    return [_conf_out(c, db, user) for c in rows]


@router.get("/projects/{code}/confirmations", response_model=list[ConfirmationOut])
def project_confirmations(code: str, status: str = Query(default="all", pattern="^(open|resolved|all)$"),
                          db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    q = select(Confirmation).where(Confirmation.project_id == p.id)
    if status != "all":
        q = q.where(Confirmation.status == status)
    return [_conf_out(c, db, user) for c in db.scalars(q.options(selectinload(Confirmation.project))
                                             .order_by(Confirmation.id.desc()))]


@router.post("/confirmations/{cid}/resolve", response_model=ConfirmationOut)
def resolve(cid: int, body: ResolveIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    c = db.get(Confirmation, cid)
    if c is None or membership(db, c.project_id, user.id) is None:
        raise HTTPException(404, "待确认事项不存在")
    try:
        cust_svc.check_can_resolve(db, user, c)   # 四期 A30：结构类定制项审批卡只给项目经理
        tradeoffs.check_can_resolve(db, user, c)  # 六期 A244：须客户高层定的取舍卡只项目经理记选定
        c = conf_svc.resolve(db, user, c, body.choice, body.resolution)
    except (conf_svc.ConfirmationError, cust_svc.CustomizationError, tradeoffs.TradeoffError) as e:
        raise HTTPException(e.status, e.detail) from e
    _after_resolve(db, user, c)
    return _conf_out(c)


def _after_resolve(db: Session, user: User, c: Confirmation) -> None:
    cust_svc.on_card_resolved(db, user, c)   # 四期 A30：定制项确认卡、审批卡处理后改定制项状态
    multifile.on_card_resolved(db, user, c)   # 五期 A61：文件增减生效落到清单；缺母版、跨文件冲突按选择重起草
    run_svc.on_card_resolved(db, c)   # 交付链在等这张卡时，卡都处理完就继续
    revise_svc.on_card_resolved(db, user, c)   # 四期 A26：客户意见都处理完、有采纳的，自动生成修订稿
    loops.on_card_resolved(db, user, c)        # 四期 A31：系统卡选重新运行、修订冲突选手工合并
    consistency.on_card_resolved(db, user, c)  # 五期 A62：一致性核对选 A，该章标需更新
    ask_now.on_card(db, user, c)               # 六期 B49：没按推荐选、我来定、方案取舍，落补经验卡进“我的任务”（不阻塞）
    freeze.on_card_resolved(db, user, c)       # 五期 A66：影响卡选刷新，受影响章标“需更新”
    rework.on_card_resolved(db, user, c)       # 五期 A80：事实更正卡选 A，平台改 D3 结构化真源
    tradeoffs.on_card_resolved(db, user, c)    # 六期 A244：取舍卡选定联动；取舍重写卡逐段采用 / 保留


def _can_resolve(db: Session, user: User, c: Confirmation) -> bool:
    try:
        cust_svc.check_can_resolve(db, user, c)
        tradeoffs.check_can_resolve(db, user, c)
    except (cust_svc.CustomizationError, tradeoffs.TradeoffError):
        return False
    return True


@router.post("/projects/{code}/deliverables/{dcode}/cards/accept-recommended")
def accept_recommended(code: str, dcode: str, db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    """五期 A54：本交付件待处理卡全部按推荐处理（记“按默认写法”，签署时向项目经理显示处数）。"""
    p = project_for_member(db, code, user)
    if not any(d.code == dcode for d in p.deliverables):
        raise HTTPException(404, "交付件不存在")
    done, skipped = conf_svc.accept_recommended(db, user, p, dcode, lambda c: _can_resolve(db, user, c))
    for c in done:
        _after_resolve(db, user, c)
    return {"resolved": len(done), "skipped": skipped}


# ---- 项目成员：成员可查看；只有本项目的项目经理能增删改 ----

class MemberOut(BaseModel):
    username: str
    display_name: str
    project_role: str


class MemberIn(BaseModel):
    project_role: str = Field(pattern="^(manager|member)$")


def _members(db: Session, p: Project) -> list[MemberOut]:
    rows = db.execute(select(User, ProjectMember.project_role).join(ProjectMember, ProjectMember.user_id == User.id)
                      .where(ProjectMember.project_id == p.id).order_by(User.username)).all()
    return [MemberOut(username=u.username, display_name=u.display_name or u.username, project_role=r) for u, r in rows]


def _require_manager(db: Session, p: Project, user: User) -> None:
    require_manager(db, user, p, "只有本项目的项目经理能调整成员", action="project.member", result="blocked")


def _managers(db: Session, p: Project) -> int:
    return db.scalar(select(func.count()).select_from(ProjectMember)
                     .where(ProjectMember.project_id == p.id, ProjectMember.project_role == PROJECT_MANAGER))


@router.get("/projects/{code}/field-matrix")
def get_field_matrix(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 A167：项目主数据按字段可改矩阵，成员可看，非成员 404。"""
    p = project_for_member(db, code, user, selectinload(Project.deliverables))
    return field_matrix.matrix(db, p, user)


@router.patch("/projects/{code}", response_model=ProjectOut)
def patch_project(code: str, body: dict[str, object], db: Session = Depends(get_db),
                  user: User = Depends(current_user)):
    """六期 A167：按字段校验；立项后只读的字段 409，只能经变更登记改。"""
    p = project_for_member(db, code, user)
    if not body:
        raise HTTPException(422, "没有要改的字段")
    try:
        field_matrix.update(db, p, user, body)
    except field_matrix.FieldError as e:
        raise HTTPException(e.status, e.detail) from e
    return _out(db, p)


def _kp(fn, *a):
    try:
        return fn(*a)
    except key_persons.KeyPersonError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/projects/{code}/key-persons")
def list_key_persons(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 A167：客户关键人，成员可看，非成员 404。"""
    p = project_for_member(db, code, user)
    return key_persons.listing(db, p, user)


@router.post("/projects/{code}/key-persons", status_code=201)
def add_key_person(code: str, body: dict[str, object], db: Session = Depends(get_db),
                   user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return key_persons.out(_kp(key_persons.add, db, p, user, body))


@router.patch("/projects/{code}/key-persons/{kid}")
def edit_key_person(code: str, kid: int, body: dict[str, object], db: Session = Depends(get_db),
                    user: User = Depends(current_user)) -> dict:
    """联系方式、角色可改；签回过的人不能改名（只能标离任 / 换人），授权书签字人姓名只能经变更登记改。"""
    p = project_for_member(db, code, user)
    return key_persons.out(_kp(key_persons.edit, db, p, user, kid, body))


@router.delete("/projects/{code}/key-persons/{kid}", status_code=204)
def delete_key_person(code: str, kid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> None:
    p = project_for_member(db, code, user)
    _kp(key_persons.remove, db, p, user, kid)


@router.post("/projects/{code}/key-persons/{kid}/leave")
def leave_key_person(code: str, kid: int, body: dict[str, object], db: Session = Depends(get_db),
                     user: User = Depends(current_user)) -> dict:
    """标离任；body.replacement 给出接任的人时同时新增（换人）。"""
    p = project_for_member(db, code, user)
    return key_persons.out(_kp(key_persons.leave, db, p, user, kid, body))


@router.get("/projects/{code}/members", response_model=list[MemberOut])
def list_members(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _members(db, project_for_member(db, code, user))


@router.get("/projects/{code}/members/{username}/work")
def member_work(code: str, username: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 A225：每人作业汇总（主问场次、起草章节、审阅签署）与成员事件；成员可看，非成员 404。"""
    p = project_for_member(db, code, user)
    got = member_events.work(db, p, username)
    if got is None:
        raise HTTPException(404, "该用户不在本项目")
    return got


@router.get("/projects/{code}/team")
def team(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """issue 1531（A231）：团队成员时间线与每人作业汇总（含已离开的人，只标离开不删）；成员可看，非成员 404。"""
    p = project_for_member(db, code, user)
    return {"today": clock.today().isoformat(), "people": member_events.team(db, p)}


@router.put("/projects/{code}/members/{username}", response_model=list[MemberOut])
def put_member(code: str, username: str, body: MemberIn, db: Session = Depends(get_db),
               user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    _require_manager(db, p, user)
    target = db.scalar(select(User).where(User.username == username))
    if target is None or not target.is_active:
        raise HTTPException(404, "用户不存在或已停用")
    if not roles_of(db, target.id) & BUSINESS_ROLES:
        raise HTTPException(422, "只有持业务角色（顾问、业务负责人、知识专家、知识管理员）的用户能加入项目")
    m = membership(db, p.id, target.id)
    if m is not None and m.project_role == PROJECT_MANAGER and body.project_role != PROJECT_MANAGER \
            and _managers(db, p) == 1:
        raise HTTPException(422, "项目至少要保留一名项目经理")
    old_role = m.project_role if m is not None else ""
    if m is None:
        db.add(ProjectMember(project_id=p.id, user_id=target.id, project_role=body.project_role,
                             added_by=user.username))
        member_events.record(db, p, username, member_events.JOIN, user.username, to_role=body.project_role)
    elif old_role != body.project_role:
        m.project_role = body.project_role
        member_events.record(db, p, username, member_events.ROLE, user.username, from_role=old_role,
                             to_role=body.project_role)
    db.flush()
    if old_role == PROJECT_MANAGER and body.project_role != PROJECT_MANAGER:   # A225：签署人换人，待签件重新确认
        member_events.on_signer_left(db, user.username, p, username)
    db.commit()
    audit.record(db, actor=user.username, action="project.member", result="allowed", project_code=p.code,
                 target=username, project_role=body.project_role)
    return _members(db, p)


@router.delete("/projects/{code}/members/{username}", response_model=list[MemberOut])
def delete_member(code: str, username: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    _require_manager(db, p, user)
    target = db.scalar(select(User).where(User.username == username))
    m = membership(db, p.id, target.id) if target else None
    if m is None:
        raise HTTPException(404, "该用户不是本项目成员")
    if m.project_role == PROJECT_MANAGER and _managers(db, p) == 1:
        raise HTTPException(422, "项目至少要保留一名项目经理")
    was_manager = m.project_role == PROJECT_MANAGER
    db.delete(m)
    member_events.record(db, p, username, member_events.LEAVE, user.username, from_role=m.project_role)
    db.flush()
    if was_manager:                                   # A225：签署人换人，待签件重新确认
        member_events.on_signer_left(db, user.username, p, username)
    db.commit()
    audit.record(db, actor=user.username, action="project.member_remove", result="allowed", project_code=p.code,
                 target=username)
    loops.transfer_member_tasks(db, user, p, username)   # 四期 A31⑥：待办卡、自评包、进行中的交付链转给项目经理
    return _members(db, p)
