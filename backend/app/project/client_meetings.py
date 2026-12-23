"""issue 1363 ①：交付设置“客户会议”表（54-v4 f-settings；驾驶舱“调整会议（合并、跳过、加会）”落到这里）。

规则：
1. 默认场次取主计划（pm_line.plan）里“产出”是一场会的里程碑，日期取预计日；主计划里一场会都没有时按
   启动会、中期汇报、方案评审、结项汇报四场、日期空着。4 周以内的小项目默认 3 场：方案评审与中期汇报合并。
2. 只存和默认不一样的项（client_meeting_plans，一场会一行）：改日期、与另一场合并、跳过、加一场会；恢复默认即删行。
3. 只有本项目项目经理能改，每次写一句理由（≤200 字，过机密级检测，只存库）；每次改动经
   plan_mandays.adjust 记一个计划版本（client_meeting=True，即“需客户确认”）。
4. 本周客户会（pm_line.week_meetings）按这里的结果出：跳过、已合并的不列，改过的日期为准，加的会列入。
审计 plan.meeting 只记会名、动作，不记理由原文。
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..core.permissions import PROJECT_MANAGER, membership
from ..models import ClientMeetingPlan, Project, User
from . import bulk, plan_mandays
from .plan_mandays import PlanError

FALLBACK = ("启动会", "中期汇报", "方案评审", "结项汇报")
SMALL_WEEKS = 4
HINT = "4 周以内的小项目默认 3 场：启动、中期与评审合并、结项"
ACTIONS = {"date": "改日期", "merge": "合并", "skip": "跳过", "restore": "恢复默认"}
MAX_NAME = 32
ACTION = "plan.meeting"


def _defaults(db: Session, p: Project, today: date | None = None, pl: dict | None = None) -> list[dict]:
    from . import pm_line

    out: list[dict] = []
    seen: set[str] = set()
    for m in (pl or pm_line.plan(db, p, today))["milestones"]:
        name = pm_line.meeting_name(m["what"])
        if name and name not in seen:
            seen.add(name)
            out.append({"name": name, "date": m["predicted"], "stage": m["stage"], "status": m["status"],
                        "slip_days": m["slip_days"]})
    if not out:
        out = [{"name": n, "date": None, "stage": "", "status": "upcoming", "slip_days": 0} for n in FALLBACK]
    if small(p):
        names = [x["name"] for x in out]
        mid = next((n for n in names if "中期" in n), "")
        for x in out:
            if mid and "评审" in x["name"]:
                x["default_merged_into"] = mid
    return out


def small(p: Project) -> bool:
    return 0 < (p.total_weeks or 0) <= SMALL_WEEKS


def _overrides(db: Session, p: Project) -> dict[str, ClientMeetingPlan]:
    rows = bulk.rows(db, "client_meeting_plans", p.id, lambda ids: bulk.group(db.scalars(   # #1422 跨项目一次取齐
        select(ClientMeetingPlan).where(ClientMeetingPlan.project_id.in_(ids)).order_by(ClientMeetingPlan.id)),
        lambda r: r.project_id))
    if rows is None:
        rows = db.scalars(select(ClientMeetingPlan).where(ClientMeetingPlan.project_id == p.id)
                          .order_by(ClientMeetingPlan.id)).all()
    return {r.name: r for r in rows}


def _label(arr: str, into: str) -> str:
    return {"merged": f"与{into}合并", "skipped": "跳过", "added": "加的会"}.get(arr, "")


def items(db: Session, p: Project, today: date | None = None, pl: dict | None = None) -> list[dict]:
    """pl：调用方已算好的 pm_line.plan（#2017 组合视图复用健康卡的主计划，免重算）。"""
    ov = _overrides(db, p)
    out = []
    for d in _defaults(db, p, today, pl):
        arr, into = ("merged", d["default_merged_into"]) if d.get("default_merged_into") else ("", "")
        row = ov.pop(d["name"], None)
        when, reason = d["date"], ""
        if row is not None:
            arr, into, reason = row.arrangement, row.merged_into, row.reason
            when = row.on_date.isoformat() if row.on_date else d["date"]
        out.append({"name": d["name"], "date": when, "default_date": d["date"], "stage": d["stage"],
                    "status": d["status"], "slip_days": d["slip_days"], "arrangement": arr, "merged_into": into, "label": _label(arr, into),
                    "reason": reason, "changed": row is not None, "custom": False})
    for row in ov.values():                     # 加的会（加了以后又跳过的仍列出）
        when = row.on_date.isoformat() if row.on_date else None
        out.append({"name": row.name, "date": when, "default_date": None, "stage": "", "status": "upcoming",
                    "slip_days": 0, "arrangement": row.arrangement, "merged_into": row.merged_into,
                    "label": _label(row.arrangement, row.merged_into), "reason": row.reason, "changed": True,
                    "custom": True})
    out.sort(key=lambda x: (x["date"] is None, x["date"] or ""))
    return out


def view(db: Session, p: Project, user: User) -> dict:
    m = membership(db, p.id, user.id)
    return {"items": items(db, p), "small_project": small(p), "hint": HINT,
            "can_edit": m is not None and m.project_role == PROJECT_MANAGER}


def live(db: Session, p: Project, today: date | None = None, pl: dict | None = None) -> list[dict]:
    """实际要开的会：去掉跳过、已合并的。"""
    return [x for x in items(db, p, today, pl) if x["arrangement"] not in ("merged", "skipped")]


def _reason(db: Session, user: User, p: Project, reason: str) -> str:
    reason = " ".join((reason or "").split())
    if not reason or len(reason) > plan_mandays.MAX_SUMMARY:
        raise PlanError(422, f"写一句理由，不超过 {plan_mandays.MAX_SUMMARY} 字")
    plan_mandays._guard(db, user, p, ACTION, reason)
    return reason


def _commit(db: Session, user: User, p: Project, name: str, act: str, reason: str) -> None:
    summary = f"客户会议：{name}{ACTIONS.get(act, '加一场会')}。{reason}"[:plan_mandays.MAX_SUMMARY]
    audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=p.code, meeting=name,
                 op=act, length=len(reason))
    plan_mandays.adjust(db, user, p, summary, 0, 0, True)          # 版本 +1、标“需客户确认”，并提交


def change(db: Session, user: User, p: Project, name: str, act: str, reason: str, on: date | None = None,
           into: str = "") -> dict:
    plan_mandays._need_manager(db, p, user, ACTION)
    if act not in ACTIONS:
        raise PlanError(422, "动作只能是改日期、合并、跳过、恢复默认")
    cur = {x["name"]: x for x in items(db, p)}
    if name not in cur:
        raise PlanError(404, "没有这场会")
    reason = _reason(db, user, p, reason)
    ov = _overrides(db, p)
    row = ov.get(name)
    if act == "restore":
        if row is not None and row.arrangement != "added":
            db.delete(row)
        elif row is not None:                   # 加的会恢复即取消跳过 / 合并
            row.arrangement, row.merged_into = "added", ""
        _commit(db, user, p, name, act, reason)
        return view(db, p, user)
    if act == "date" and on is None:
        raise PlanError(422, "改日期要给新日期")
    if act == "merge":
        target = cur.get(into)
        if not into or into == name or target is None or target["arrangement"] in ("merged", "skipped"):
            raise PlanError(422, "只能并入另一场要开的会")
    if row is None:
        row = ClientMeetingPlan(project_id=p.id, name=name, arrangement="", merged_into="", updated_by=user.username)
        db.add(row)
    if act == "date":
        row.on_date = on
        if row.arrangement in ("merged", "skipped"):
            row.arrangement, row.merged_into = ("added" if cur[name]["custom"] else ""), ""
    elif act == "merge":
        row.arrangement, row.merged_into = "merged", into
    else:
        row.arrangement, row.merged_into = "skipped", ""
    row.reason, row.updated_by, row.updated_at = reason, user.username, utcnow()
    _commit(db, user, p, name, act, reason)
    return view(db, p, user)


def add(db: Session, user: User, p: Project, name: str, on: date | None, reason: str) -> dict:
    plan_mandays._need_manager(db, p, user, ACTION)
    name = " ".join((name or "").split())
    if not name or len(name) > MAX_NAME:
        raise PlanError(422, f"会名必填，不超过 {MAX_NAME} 字")
    plan_mandays._guard(db, user, p, ACTION, name)
    reason = _reason(db, user, p, reason)
    if any(x["name"] == name for x in items(db, p)):
        raise PlanError(409, "已有同名的会")
    db.add(ClientMeetingPlan(project_id=p.id, name=name, arrangement="added", merged_into="", on_date=on,
                             reason=reason, updated_by=user.username))
    _commit(db, user, p, name, "add", reason)
    return view(db, p, user)
