"""三期 B17②“我的任务”接口（规则见 app/project/my_tasks.py）。业务角色可用。

GET  /api/my-tasks          （rechecking：走查 C5 本人认可后等单格重算的；?brief=true 只给条目与计数，#1403）各类待办合一（业务角色；六期 #922 起系统管理员也可，只有“网关排队”卡）（原工作台已并入）；五期 A84 按急缓分层、按事情类型分类，
                            排序值 = 紧迫度 ÷ 预估工时（项目、知识同一口径），超出每日额度的折叠
GET  /api/my-tasks/meetings  六期 A174：本周客户会（本人所在项目、主计划会议节点预计日落在本周），点项进对应会议节点
GET  /api/my-tasks/locate   六期 F2（F10）：不在本人清单里的卡在谁那里（只答知识侧派给谁的显示名，项目卡不外露；只给业务角色）
GET  /api/my-tasks/group    五期 A64③“全组”：知识侧待办的全组表（派给谁、等了几天），只给知识专家 / 知识管理员
POST /api/my-tasks/return   退回一项（记退回事件、排队由 Agent 重写）；不在本人待办里的 404
POST /api/my-tasks/trade    #791：负责人对“排不上，需取舍”卡做决定（加人 / 延期 / 放弃该章）；只给业务负责人
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core import audit
from ..core.auth import current_user
from ..core.db import get_db
from ..kb import cell_recheck
from ..core.permissions import (BUSINESS_ROLES, KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD, SYS_ADMIN, require_any,
                                require_business)
from ..models import User
from ..project import capacity_trade as ct
from ..project import my_tasks as mt
from ..project import pm_line
from ..services import guard

router = APIRouter(prefix="/api/my-tasks", tags=["my-tasks"])


class FieldOut(BaseModel):
    name: str
    label: str
    value: str
    uncertain: bool


class CardItem(BaseModel):
    name: str
    label: str
    value: str


class NamedCount(BaseModel):
    name: str
    count: int


class OverdueRow(BaseModel):
    kind: str
    kind_name: str
    title: str
    assignee: str
    days: int


class TaskOut(BaseModel):
    kind: str
    ref_id: int
    title: str
    link: str
    project_code: str
    impact: float
    uncertainty: float
    score: float
    blocked: str
    folded: bool
    returnable: bool
    fields: list[FieldOut]
    situation: str = ""        # 四期 A29 统一卡片格式：情况、补充、推荐处理按钮、影响说明、预计分钟数
    supplement: str = ""
    action: str = ""
    impact_text: str = ""
    minutes: int = 0
    layer: str = ""            # 五期 A84：急缓分层 today / week / wait
    group: str = ""            # 事情类型 sign / approve / exception / material
    domain: str = ""           # 项目 project / 知识 knowledge
    priority: float = 0.0      # 排序值 = 紧迫度 ÷ 预估工时（项目卡、知识卡同一口径）
    know_type: str = ""        # 知识任务 5 类之一；项目卡、例外卡为空
    card: list[CardItem] = []  # 知识任务卡固定 5 项
    count: int = 1             # 五期 A93：同批次知识待办聚合，一张卡代表几条
    batch: str = ""
    refs: list[int] = []       # 六期 A173：这张卡代表的各条 ref_id（单条卡即自身）
    overdue: bool = False      # 六期 F2：已超时提醒或过了截止日（驾驶舱“本项目待办 · 逾期”）
    part: int = 0              # 六期 F2（F31）：超 15 分钟的聚合卡拆份，第几份
    due: str = ""               # 六期 A247（总成 2.10）：截止日 ISO，“待你处理”卡片显示；无则空
    items: list[OverdueRow] = []  # #1234 K2：超期汇总卡卡内明细（事项、派给、已等天数）
    proxy_for: str = ""        # 六期 #1767（F.7）：代理卡代谁（用户名），去办时请求带 X-Proxy-For；本人卡为空
    proxy_label: str = ""      # 卡上标“代 〈某人〉”


class KindOut(BaseModel):
    name: str
    available: bool
    count: int


class WeekOut(BaseModel):
    cap_minutes: int
    planned_minutes: int


class RecheckOut(BaseModel):
    job: int
    doc_id: str


class MyTasksOut(BaseModel):
    quota: int
    folded: int
    weights: dict[str, float]
    kinds: dict[str, KindOut]
    tasks: list[TaskOut]
    member_projects: int
    pending: int = 0           # 待处理数
    minutes: int = 0           # 预计分钟数合计
    auto_done: int = 0         # 本周 AI 已自动办完多少件（只给计数）
    layers: dict[str, NamedCount] = {}
    groups: dict[str, NamedCount] = {}
    domains: dict[str, int] = {}
    queued: int = 0            # A84：超出每人知识卡上限、排队由平台按序派发的条数（只给计数）
    week: WeekOut | None = None  # 六期 A97：知识专家本周工时（上限、已排），我的任务右栏；其他角色为空
    total: int = 0             # 六期 A195：排好序的卡片总数（分页时 tasks 只是其中一页）
    counts: dict[str, int] = {}  # #1998：按全部卡片计（分页不影响）today / week / later / overdue / done_this_week（本周已完成，后端真数）/ total
    refreshing: bool = False   # #1998：有来源过期、刷新已排队，本次先给的是上次算好的数据
    rechecking: list[RecheckOut] = []  # 走查 C5：本人认可 / 通过后“已处理 · 等重算”（单格增量重算排队或进行中）


class GroupRow(BaseModel):
    kind: str
    kind_name: str
    ref_id: int
    title: str
    link: str
    assignee: str              # 派给谁；空 = 待派或该角色任一人可办
    impact: float
    priority: float = 0.0      # 六期 F2（F03）：与“我的”同一排序值
    overdue: str               # 已提醒 / 已升级 / 空
    days: int                  # 已等天数


class GroupOut(BaseModel):
    rows: list[GroupRow]       # #1403：按排序只给前 limit 条（试用机放大一档 1.8 万行）
    kinds: dict[str, int]      # 各类条数按全部计
    total: int = 0             # 全组共多少条
    limit: int = 0


class ReturnIn(BaseModel):
    kind: str = Field(max_length=24)
    ref_id: int
    reason: str = Field(min_length=1, max_length=200)


class ReturnOut(BaseModel):
    id: int
    status: str
    job_id: int | None


@router.get("", response_model=MyTasksOut, dependencies=[Depends(require_any(*BUSINESS_ROLES, SYS_ADMIN))])
def my_tasks(brief: bool = Query(False), offset: int = Query(0, ge=0), limit: int | None = Query(None, ge=1, le=500),
             db: Session = Depends(get_db), user: User = Depends(current_user)) -> MyTasksOut:
    """brief=true（#1403 计数参数）：左栏角标、顾问抽屉、驾驶舱只要条目与计数，不带卡内预填字段、知识卡 5 项、超期明细。
    offset / limit（六期 A195）：只给排好序的其中一页，计数照旧按全部（#1998 counts 含逾期与本周已完成）；不给 limit 为全部。"""
    s = mt.summary(db, user)
    page = s["tasks"][offset:None if limit is None else offset + limit]
    today = date.today()
    tasks = [TaskOut(kind=t.kind, ref_id=t.ref_id, title=t.title, link=t.link, project_code=t.project_code,
                     impact=t.impact, uncertainty=t.uncertainty, score=t.score, blocked=t.blocked, folded=t.folded,
                     returnable=t.kind in mt.RETURNABLE and not t.blocked and t.count == 1 and not t.part,
                     fields=[] if brief else [FieldOut(**f) for f in t.fields], situation=t.situation, supplement=t.supplement,
                     action=t.action, impact_text=t.impact_text, minutes=t.minutes, layer=t.layer, group=t.group,
                     domain=t.domain, priority=t.priority, know_type=t.know_type,
                     card=[] if brief else [CardItem(**x) for x in t.card()], count=t.count, batch=t.batch,
                     refs=list(t.refs) or [t.ref_id],
                     overdue=t.overdue_on(today), part=t.part, due=t.due.isoformat() if t.due else "",
                     items=[] if brief else [OverdueRow(**x) for x in t.items], proxy_for=t.proxy_for,
                     proxy_label=f"代 {t.proxy_name}" if t.proxy_for else "") for t in page]
    return MyTasksOut(quota=s["quota"], folded=s["folded"], weights=s["weights"],
                      kinds={k: KindOut(**v) for k, v in s["kinds"].items()}, tasks=tasks,
                      member_projects=s["member_projects"], pending=s["pending"], minutes=s["minutes"],
                      auto_done=s["auto_done"], layers={k: NamedCount(**v) for k, v in s["layers"].items()},
                      groups={k: NamedCount(**v) for k, v in s["groups"].items()}, domains=s["domains"],
                      queued=s["queued"], week=s["week"], total=len(s["tasks"]),
                      counts=s["counts"], refreshing=s["refreshing"],
                      rechecking=[RecheckOut(**r) for r in cell_recheck.rechecking(db, user.username)])


GROUP_LIMIT = 200                                      # #1403：全组表默认只给前 200 条


@router.get("/group", response_model=GroupOut,
            dependencies=[Depends(require_any(KNOWLEDGE_EXPERT, KNOWLEDGE_ADMIN))])
def group_tasks(limit: int = Query(GROUP_LIMIT, ge=1, le=1000), db: Session = Depends(get_db)) -> GroupOut:
    rows = mt.group(db)
    kinds: dict[str, int] = {}
    for r in rows:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    return GroupOut(rows=[GroupRow(**r) for r in rows[:limit]], kinds=kinds, total=len(rows), limit=limit)


class LocateOut(BaseModel):
    state: str                 # other 在别人那里 / none 已处理或不在你的待办里
    who: str
    title: str


# 二轮渗透 R2-01：只给业务角色；系统管理员、审计员三权分立，不看知识侧待办的标题与经办人
@router.get("/locate", response_model=LocateOut, dependencies=[Depends(require_business)])
def locate(kind: str = Query(max_length=32), ref_id: int = Query(ge=0), db: Session = Depends(get_db)) -> LocateOut:
    return LocateOut(**mt.locate(db, kind, ref_id))


@router.post("/return", response_model=ReturnOut, status_code=202, dependencies=[Depends(require_business)])
def return_task(body: ReturnIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ReturnOut:
    if guard.check(body.reason).blocked:
        audit.record(db, actor=user.username, action="tasks.return", result="blocked", kind=body.kind,
                     ref_id=body.ref_id, length=len(body.reason), reason="guard")
        raise HTTPException(422, "退回意见含机密级内容，请删去后再提交")
    try:
        ret = mt.return_task(db, user, body.kind, body.ref_id, body.reason)
    except mt.TaskError as e:
        raise HTTPException(e.status, e.detail) from e
    audit.record(db, actor=user.username, action="tasks.return", result="ok", kind=body.kind, ref_id=body.ref_id,
                 length=len(body.reason), job_id=ret.job_id)
    return ReturnOut(id=ret.id, status=ret.status, job_id=ret.job_id)


class TradeIn(BaseModel):
    expert_id: int
    choice: str = Field(max_length=8)        # add 加人 / delay 延期 / drop 放弃该章


class TradeOut(BaseModel):
    id: int
    choice: str


@router.post("/trade", response_model=TradeOut, dependencies=[Depends(require_any(PROJECT_LEAD))])
def trade(body: TradeIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> TradeOut:
    try:
        row = ct.decide(db, user, body.expert_id, body.choice)
    except mt.TaskError as e:
        raise HTTPException(e.status, e.detail) from e
    audit.record(db, actor=user.username, action="tasks.trade", result="ok", kind=ct.KIND, ref_id=body.expert_id,
                 choice=body.choice)
    return TradeOut(id=row.id, choice=ct.CHOICES[body.choice])


@router.get("/meetings", dependencies=[Depends(require_business)])
def week_meetings(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """六期 A174：本周客户会（跨项目，只列本人所在项目；规则见 app/project/pm_line.week_meetings）。"""
    return pm_line.week_meetings(db, user)
