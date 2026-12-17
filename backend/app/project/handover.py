"""issue 1363 ②：团队转交（54-v4 f-handover：某人调去其他项目，手上的工作一键交给新人，交接摘要由 Agent 生成）。

流程：项目经理选交出人、接手人（都须是本项目成员、不能是同一人）→ 平台清点要一并转交的：
  待办 = 交出人发起、未处理的确认卡；交付件主写 = 交出人最后写入、未签署的交付件；
  访谈场次 = 访谈日程不分人（InterviewSchedule 无负责人字段），记 0。
→ Agent（report-writer，经 agents/call.py → 网关）按清点结果写交接摘要草稿；严格保护、模型不可用时由程序按清点结果拼一段。
→ 项目经理可改摘要（改过的先过机密级检测）后确认转交：上述待办、主写改到接手人名下，转交记录 done。
只给项目成员看；只有本项目项目经理能发起和确认。审计 project.handover 只记人、条数、长度，不记摘要原文。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.db import utcnow
from ..core.permissions import membership
from ..models import Confirmation, Deliverable, Handover, Project, User
from ..services import gateway, guard
from . import member_events, plan_mandays
from .plan_mandays import PlanError

AGENT = "report-writer"
ACTION = "project.handover"
MAX_SUMMARY = 2000
TASK = ("任务：给接手的顾问写一段交接摘要（200 字以内的中文段落，不分条），说清交出人手上的交付件进度、未处理的待办和"
        "要注意的口径。只依据下面给出的清单，不编造；不出现口令、密钥、IP、个人信息；不写测评、认证结论。只输出摘要正文。")
STATUS = {"not_started": "未开始", "drafting": "起草中", "review": "待审核", "signed": "已签署"}


def _member(db: Session, p: Project, username: str) -> User | None:
    u = db.scalar(select(User).where(User.username == username))
    return u if u is not None and membership(db, p.id, u.id) is not None else None


def _work(db: Session, p: Project, username: str) -> tuple[list[Confirmation], list[Deliverable]]:
    cards = db.scalars(select(Confirmation).where(Confirmation.project_id == p.id, Confirmation.status == "open",
                                                  Confirmation.created_by == username)
                       .order_by(Confirmation.id)).all()
    ds = db.scalars(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.updated_by == username,
                                              Deliverable.status != "signed").order_by(Deliverable.code)).all()
    return list(cards), list(ds)


def _program(cards: list[Confirmation], ds: list[Deliverable]) -> str:
    parts = []
    if ds:
        parts.append("主写交付件 " + "、".join(f"{d.code} {d.title}（{STATUS.get(d.status, d.status)}）" for d in ds))
    if cards:
        parts.append(f"未处理待办 {len(cards)} 条：" + "；".join(c.title for c in cards[:5]))
    return "。".join(parts) + "。" if parts else "交出人名下没有未完成的交付件和待办。"


def _summary(db: Session, user: User, p: Project, cards: list[Confirmation], ds: list[Deliverable]) -> tuple[str, bool]:
    """返回 (摘要, 是否 Agent 生成)。"""
    facts = _program(cards, ds)
    if p.tier == "strict":
        return facts, False
    try:
        res = call.call(db, AGENT, f"交接清单：{facts}", actor=user.username, extra=TASK, project=p)
    except (gateway.GatewayError, call.OutputInvalid, call.AgentUnavailable, call.QualificationBlocked):
        return facts, False
    text = (res.completion.text or "").strip()[:MAX_SUMMARY]
    if res.completion.demo or not text or guard.check(text).blocked:
        return facts, False
    return text, True


def out(h: Handover) -> dict:
    return {"id": h.id, "from_user": h.from_user, "to_user": h.to_user, "summary": h.summary, "status": h.status,
            "counts": {"todos": h.todos, "deliverables": h.deliverables, "interviews": 0},
            "created_by": h.created_by, "created_at": h.created_at, "done_at": h.done_at}


def listing(db: Session, p: Project) -> dict:
    rows = db.scalars(select(Handover).where(Handover.project_id == p.id).order_by(Handover.id.desc())).all()
    return {"items": [out(h) for h in rows]}


def draft(db: Session, user: User, p: Project, from_user: str, to_user: str) -> dict:
    plan_mandays._need_manager(db, p, user, ACTION)
    if not from_user or from_user == to_user:
        raise PlanError(422, "交出人和接手人不能是同一人")
    if _member(db, p, from_user) is None or _member(db, p, to_user) is None:
        raise PlanError(422, "交出人和接手人都须是本项目成员，先在团队里加人")
    cards, ds = _work(db, p, from_user)
    text, by_agent = _summary(db, user, p, cards, ds)
    h = Handover(project_id=p.id, from_user=from_user, to_user=to_user, summary=text, status="draft",
                 todos=len(cards), deliverables=len(ds), created_by=user.username)
    db.add(h)
    db.flush()
    audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=p.code, op="draft",
                 handover=h.id, todos=len(cards), deliverables=len(ds), agent=by_agent, length=len(text))
    db.commit()
    db.refresh(h)
    return {**out(h), "by_agent": by_agent}


def confirm(db: Session, user: User, p: Project, hid: int, summary: str | None) -> dict:
    plan_mandays._need_manager(db, p, user, ACTION)
    h = db.get(Handover, hid)
    if h is None or h.project_id != p.id:
        raise PlanError(404, "没有这条转交")
    if h.status != "draft":
        raise PlanError(409, "已确认转交过")
    if summary is not None:
        summary = summary.strip()
        if not summary or len(summary) > MAX_SUMMARY:
            raise PlanError(422, f"交接摘要必填，不超过 {MAX_SUMMARY} 字")
        plan_mandays._guard(db, user, p, ACTION, summary)
        h.summary = summary
    if _member(db, p, h.to_user) is None:
        raise PlanError(422, "接手人已不是本项目成员")
    cards, ds = _work(db, p, h.from_user)
    for c in cards:
        c.created_by = h.to_user
    for d in ds:
        d.updated_by = h.to_user
    h.todos, h.deliverables, h.status, h.done_at = len(cards), len(ds), "done", utcnow()
    member_events.record(db, p, h.from_user, member_events.HANDOVER, user.username, to_user=h.to_user)   # A225
    audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=p.code, op="confirm",
                 handover=h.id, todos=len(cards), deliverables=len(ds), length=len(h.summary))
    db.commit()
    db.refresh(h)
    return out(h)
