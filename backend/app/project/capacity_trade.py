"""六期 A97 后续（#791）：专家本周工时排满 → “排不上，需取舍”卡给负责人。

依据：《平台整体设计总成》2.3“排不上，需取舍”行与容量行；知识中心 v3.2 4.3（示意 27 d:trade 抽屉）。

- 每位知识专家的知识任务卡按排序值累计预计分钟（与 A97 右栏同一口径），装不下本周工时
  （TASKS_EXPERT_WEEK_MINUTES）的叫“排不上”；其中影响在办项目的（被在办项目引用的条目、有项目要用的缺口），
  每位专家每周汇成一张取舍卡给咨询业务负责人。没有项目要用的只排队，不打扰负责人。
- 负责人选加人 / 延期 / 放弃该章，记一条 task_returns（kind=capacity_trade，status=decided，reason=选项码，
  无迁移）和审计；本周内不再出卡，下周按当时排队情况重算。选项的落实（借调专家、改主计划、写稿处标“把握不大”）
  由负责人在对应页面办，这里只留决定。
- 卡上只给张数、分钟数和在办项目数，不给项目代号或条目名：负责人不一定是这些项目的成员（红线 6）。
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.permissions import KNOWLEDGE_EXPERT, PROJECT_LEAD, roles_of
from ..models import TaskReturn, User
from . import my_tasks as mt

KIND = "capacity_trade"
DECIDED = "decided"
CHOICES = {"add": "加人", "delay": "延期", "drop": "放弃该章"}
OPTIONS = "可选：加人（临时借调其他专家）/ 延期（在办项目推迟用到这些知识）/ 放弃该章（写稿处标“勉强”）"
CST = timezone(timedelta(hours=8))


def _week_minutes() -> int:
    return get_settings().tasks_expert_week_minutes


def _expert_tasks(db: Session, user: User) -> list[mt.Task]:
    return mt.collect(db, user, routed=True)


def affects(t: mt.Task) -> bool:
    return bool(t.projects) or t.demand > 0


def overflow(ranked: list[mt.Task], minutes: int) -> list[mt.Task]:
    """按排序值累计知识任务卡的预计分钟，装不下 minutes 的（与条数上限无关：条数只管显示，工时才是排不上）。"""
    used, out = 0, []
    for t in ranked:
        if not t.know_type:
            continue
        if used + t.minutes > minutes:
            out.append(t)
        else:
            used += t.minutes
    return out


def _week_start(now: datetime | None = None) -> datetime:
    today = (now or datetime.now(UTC)).astimezone(CST).date()
    monday = today - timedelta(days=today.weekday())
    return datetime(monday.year, monday.month, monday.day, tzinfo=CST).astimezone(UTC)


def _decided(db: Session) -> set[int]:
    return set(db.scalars(select(TaskReturn.ref_id).where(TaskReturn.kind == KIND, TaskReturn.status == DECIDED,
                                                          TaskReturn.created_at >= _week_start())))


def pending(db: Session) -> list[dict]:
    """本周还没取舍、且有影响在办项目的卡排不上的专家。"""
    cap, w, done = _week_minutes(), mt.weights(), _decided(db)
    experts = list(db.scalars(select(User).where(User.username.in_(mt.holders(db, KNOWLEDGE_EXPERT))).order_by(User.id)))
    out = []
    with mt.shared_reads(), mt.lean():               # #950：逐位专家收集待办，与人无关的读取只做一次
        mt.prefetch_people(db, [u for u in experts if u.id not in done])   # #1403：逐人读取也批量做一次
        for u in experts:
            if u.id in done:
                continue
            over = [t for t in overflow(mt.rank(_expert_tasks(db, u), w), cap) if affects(t)]
            if not over:
                continue
            projects = {p for t in over for p in t.projects}
            dues = [t.due for t in over if t.due]
            out.append({"expert": u, "cap": cap, "cards": sum(t.count for t in over),
                        "minutes": sum(t.minutes for t in over),
                        "projects": len(projects) + sum(t.demand for t in over if not t.projects),
                        "due": min(dues) if dues else None})
    return out


def _hours(m: int) -> str:
    return f"{m / 60:g} 小时" if m % 30 == 0 else f"{m} 分钟"


def tasks(db: Session, user: User) -> list[mt.Task]:
    if PROJECT_LEAD not in roles_of(db, user.id):
        return []
    out = []
    for p in pending(db):
        u: User = p["expert"]
        name = u.display_name or u.username
        due: date | None = p["due"]
        out.append(mt.Task(
            kind=KIND, ref_id=u.id, link=f"/my-tasks?trade={u.id}", impact=1.0 + min(p["projects"], 4) * 0.5,
            title=f"取舍：知识专家 {name} 本周 {_hours(p['cap'])}已排满，另有 {p['cards']} 张卡"
                  f"（共 {p['minutes']} 分钟）排不上",
            supplement=OPTIONS, due=due,
            impact_text=f"影响 {p['projects']} 个在办项目" + (f"，最早 {due.isoformat()} 要用" if due else "")))
    return out


def decide(db: Session, user: User, expert_id: int, choice: str) -> TaskReturn:
    """负责人对一位专家本周的取舍做决定；本周没有这张卡（已决定、没排满或不是专家）的 404。"""
    if choice not in CHOICES:
        raise mt.TaskError(422, "只能选加人、延期或放弃该章")
    if PROJECT_LEAD not in roles_of(db, user.id) or all(p["expert"].id != expert_id for p in pending(db)):
        raise mt.TaskError(404, "没有这张取舍卡")
    row = TaskReturn(kind=KIND, ref_id=expert_id, project_id=None, user_id=user.id, reason=choice, status=DECIDED)
    db.add(row)
    db.commit()
    return row
