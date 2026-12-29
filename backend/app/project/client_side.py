"""issue 1372（#910 子单，54-v4 计划 › 客户侧安排、交付设置 › 对外格式）：客户侧安排与对外格式字段。

客户侧安排（GET /client-schedule 的 depts / suggestions / prereads）：
1. 按部门 × 周算客户要花的小时（估）：访谈按访谈日程现算（起止时间，缺省 1 小时）、预读按会前预读说明的分钟数落在
   开会那周，其余是项目经理补的事（client_side_tasks：资料补交、待确认、关口签字、会后确认、会务、其他）。
2. 超过启动会约定的每周上限（client_profiles.weekly_limit，默认 4 小时）标 over；Agent 调整建议是程序规则：
   超负荷那周里能挪的事（资料补交、待确认、会后确认、其他）从大到小，先试挪到前一周（不早于本周），再试后一周，
   挪过去不超上限才建议；项目经理一键采纳即改那件事的周，只收当前建议里的挪法。
3. 会前预读说明一场会 × 一个部门一行（读什么、约几分钟、会上要做的决定、谁必须到）；会取交付设置“客户会议”实际要开的会，
   下一场有日期的会按那周有事的部门自动列草稿行，由项目经理填；平台不代发。
对外格式（GET /client-template 的 format / cover）：交付语言、联合署名、术语映射（我方用词 → 客户叫法），封面预览字段。
只有本项目项目经理能改；文字过机密级检测，只存库，审计只记长度和条数。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import clock
from ..core import audit
from ..core.db import utcnow
from ..models import ClientPreread, ClientProfile, ClientSideTask, InterviewSchedule, Project, User
from ..services import rule_set
from .plan_mandays import PlanError, _guard, _need_manager, monday

KINDS = {"material": "资料补交", "confirm": "待确认", "sign": "关口签字", "review": "会后确认", "logistics": "会务",
         "other": "其他"}
MOVABLE = {"material", "confirm", "review", "other"}
LANGUAGES = ("中文", "英文", "中英双语")
DEFAULT_LIMIT = 4.0
MAX_HOURS = 40.0
MAX_TERMS = 200
NOTE = "单位：小时（估）；超过约定每周上限标超负荷；会前预读说明随会议通知由你发出，平台不代发"


def profile(db: Session, p: Project) -> ClientProfile | None:
    return db.get(ClientProfile, p.id)


def _profile_or_new(db: Session, p: Project) -> ClientProfile:
    row = profile(db, p)
    if row is None:
        row = ClientProfile(project_id=p.id, weekly_limit=DEFAULT_LIMIT, language=LANGUAGES[0], co_sign="",
                            term_map=[], updated_by="")
        db.add(row)
    return row


def _limit(db: Session, p: Project) -> float:
    row = profile(db, p)
    return row.weekly_limit if row is not None else DEFAULT_LIMIT


def _hours(s: dict) -> float:
    try:
        a = datetime.strptime(str(s.get("start", "")), "%H:%M")
        b = datetime.strptime(str(s.get("end", "")), "%H:%M")
    except ValueError:
        return 1.0
    h = (b - a).total_seconds() / 3600
    return round(h, 2) if h > 0 else 1.0


def _meetings(db: Session, p: Project) -> list[dict]:
    from . import client_meetings
    return [m for m in client_meetings.items(db, p) if m["arrangement"] not in ("skipped", "merged")]


def _items(db: Session, p: Project, meetings: list[dict]) -> list[dict]:
    out: list[dict] = []
    row = db.scalars(select(InterviewSchedule).where(InterviewSchedule.project_id == p.id)).first()
    for s in (row.sessions if row else []) or []:
        try:
            d = date.fromisoformat(str(s.get("date", "")))
        except ValueError:
            continue
        out.append({"id": None, "dept": str(s.get("role") or "未填部门"), "week": monday(d), "hours": _hours(s),
                    "label": "访谈", "kind": "interview", "movable": False})
    when = {m["name"]: m["date"] for m in meetings if m["date"]}
    for r in db.scalars(select(ClientPreread).where(ClientPreread.project_id == p.id)):
        if r.minutes and r.meeting in when:
            out.append({"id": None, "dept": r.dept, "week": monday(date.fromisoformat(when[r.meeting])),
                        "hours": round(r.minutes / 60, 2), "label": f"预读 · {r.meeting}", "kind": "preread",
                        "movable": False})
    for t in db.scalars(select(ClientSideTask).where(ClientSideTask.project_id == p.id).order_by(ClientSideTask.id)):
        out.append({"id": t.id, "dept": t.dept, "week": t.week, "hours": t.hours, "label": t.label, "kind": t.kind,
                    "movable": t.kind in MOVABLE})
    return out


def _grid(items: list[dict]) -> dict[str, dict[date, list[dict]]]:
    g: dict[str, dict[date, list[dict]]] = {}
    for i in items:
        g.setdefault(i["dept"], {}).setdefault(i["week"], []).append(i)
    return g


def _total(xs: list[dict]) -> float:
    return round(sum(x["hours"] for x in xs), 2)


def _suggest(items: list[dict], limit: float, today: date) -> list[dict]:
    load: dict[tuple[str, date], float] = {}
    for i in items:
        load[(i["dept"], i["week"])] = load.get((i["dept"], i["week"]), 0) + i["hours"]
    this = monday(today)
    out = []
    cellmap = [((d, w), xs) for d, ws in _grid(items).items() for w, xs in ws.items()]
    for (dept, wk), cells in sorted(cellmap, key=lambda c: c[0]):
        movable = sorted((x for x in cells if x["movable"]), key=lambda x: (-x["hours"], x["id"]))
        for x in movable:
            if load[(dept, wk)] <= limit:
                break
            for to in (wk - timedelta(days=7), wk + timedelta(days=7)):
                if to < this or load.get((dept, to), 0) + x["hours"] > limit:
                    continue
                load[(dept, wk)] -= x["hours"]
                load[(dept, to)] = load.get((dept, to), 0) + x["hours"]
                way = "提前" if to < wk else "推后"
                out.append({"task_id": x["id"], "dept": dept, "label": x["label"], "hours": x["hours"],
                            "from_week": wk.isoformat(), "to_week": to.isoformat(),
                            "text": f"{dept} {wk.isoformat()} 那周 {_total(cells):g} 小时，超过约定每周 {limit:g} 小时："
                                    f"“{x['label']}”{way}到 {to.isoformat()} 那周"})
                break
    return out


def _prereads(db: Session, p: Project, meetings: list[dict], grid: dict[str, dict[date, list[dict]]],
              today: date) -> list[dict]:
    stored: dict[str, list[ClientPreread]] = {}
    for r in db.scalars(select(ClientPreread).where(ClientPreread.project_id == p.id).order_by(ClientPreread.id)):
        stored.setdefault(r.meeting, []).append(r)
    nxt = next((m["name"] for m in meetings if m["date"] and m["date"] >= today.isoformat()), None)
    out = []
    for m in meetings:
        rows = [{"id": r.id, "dept": r.dept, "material": r.material, "minutes": r.minutes, "decision": r.decision,
                 "attendees": r.attendees, "draft": False} for r in stored.get(m["name"], [])]
        if m["name"] == nxt:
            wk = monday(date.fromisoformat(m["date"]))
            have = {r["dept"] for r in rows}
            rows += [{"id": None, "dept": d, "material": "", "minutes": 0, "decision": "", "attendees": "",
                      "draft": True} for d in sorted(grid) if wk in grid[d] and d not in have]
        out.append({"meeting": m["name"], "date": m["date"], "next": m["name"] == nxt, "rows": rows})
    return out


def view(db: Session, p: Project, today: date | None = None) -> dict[str, Any]:
    today = today or clock.today()
    meetings = _meetings(db, p)
    items = _items(db, p, meetings)
    limit = _limit(db, p)
    grid = _grid(items)
    weeks = sorted({i["week"] for i in items})
    rows = []
    for dept in sorted(grid):
        cells = []
        for w in weeks:
            xs = grid[dept].get(w, [])
            cells.append({"hours": _total(xs), "over": _total(xs) > limit,
                          "items": [{"id": x["id"], "label": x["label"], "hours": x["hours"], "kind": x["kind"],
                                     "movable": x["movable"]} for x in xs]})
        rows.append({"dept": dept, "cells": cells, "over": any(c["over"] for c in cells)})
    return {"limit": limit, "daily_max": int(rule_set.delivery_value(rule_set.ONSITE_DAILY_MAX_KEY, db)), "kinds": KINDS, "note_hours": NOTE,
            "depts": {"weeks": [w.isoformat() for w in weeks], "this_week": monday(today).isoformat(), "rows": rows},
            "suggestions": _suggest(items, limit, today), "prereads": _prereads(db, p, meetings, grid, today)}


def _text(db: Session, user: User, p: Project, action: str, *texts: str) -> None:
    _guard(db, user, p, action, "\n".join(t for t in texts if t))


def add_task(db: Session, user: User, p: Project, dept: str, week: date, hours: float, label: str,
             kind: str) -> ClientSideTask:
    action = "plan.client_task"
    dept, label = (dept or "").strip(), (label or "").strip()
    if kind not in KINDS or not dept or not label or not (0 < hours <= MAX_HOURS):
        raise PlanError(422, f"部门、事项必填，类型取 {'、'.join(KINDS.values())}，小时在 0～{MAX_HOURS:g} 之间")
    _need_manager(db, p, user, action)
    _text(db, user, p, action, dept, label)
    t = ClientSideTask(project_id=p.id, dept=dept, week=monday(week), hours=round(hours, 2), label=label, kind=kind,
                       created_by=user.username, updated_at=utcnow())
    db.add(t)
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, task=t.id,
                 kind=kind, hours=t.hours, length=len(label))
    db.commit()
    return t


def _task(db: Session, p: Project, tid: int) -> ClientSideTask:
    t = db.get(ClientSideTask, tid)
    if t is None or t.project_id != p.id:
        raise PlanError(404, "没有这件事")
    return t


def delete_task(db: Session, user: User, p: Project, tid: int) -> None:
    action = "plan.client_task_delete"
    _need_manager(db, p, user, action)
    t = _task(db, p, tid)
    db.delete(t)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, task=tid)
    db.commit()


def adopt(db: Session, user: User, p: Project, tid: int, week: date, today: date | None = None) -> None:
    action = "plan.client_adopt"
    _need_manager(db, p, user, action)
    t = _task(db, p, tid)
    today = today or clock.today()
    items = _items(db, p, _meetings(db, p))
    if not any(s["task_id"] == tid and s["to_week"] == monday(week).isoformat()
               for s in _suggest(items, _limit(db, p), today)):
        raise PlanError(409, "安排已变，这条建议不再适用，请刷新后再看")
    old, t.week, t.updated_at = t.week, monday(week), utcnow()
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, task=tid,
                 from_week=old.isoformat(), to_week=t.week.isoformat())
    db.commit()


def set_limit(db: Session, user: User, p: Project, hours: float) -> None:
    action = "plan.client_limit"
    if not (0 < hours <= MAX_HOURS):
        raise PlanError(422, f"每周上限在 0～{MAX_HOURS:g} 小时之间")
    _need_manager(db, p, user, action)
    row = _profile_or_new(db, p)
    row.weekly_limit, row.updated_by, row.updated_at = round(hours, 2), user.username, utcnow()
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, hours=row.weekly_limit)
    db.commit()


def set_preread(db: Session, user: User, p: Project, meeting: str, dept: str, material: str, minutes: int,
                decision: str, attendees: str) -> None:
    action = "plan.client_preread"
    meeting, dept = (meeting or "").strip(), (dept or "").strip()
    if not dept or not (0 <= minutes <= 600):
        raise PlanError(422, "部门必填，预读分钟在 0～600 之间")
    _need_manager(db, p, user, action)
    if meeting not in {m["name"] for m in _meetings(db, p)}:
        raise PlanError(404, "交付设置“客户会议”里没有这场会")
    _text(db, user, p, action, dept, material, decision, attendees)
    row = db.scalars(select(ClientPreread).where(ClientPreread.project_id == p.id, ClientPreread.meeting == meeting,
                                                 ClientPreread.dept == dept)).first()
    if row is None:
        row = ClientPreread(project_id=p.id, meeting=meeting, dept=dept)
        db.add(row)
    row.material, row.minutes, row.decision, row.attendees = material.strip(), minutes, decision.strip(), attendees.strip()
    row.updated_by, row.updated_at = user.username, utcnow()
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, meeting=meeting,
                 minutes=minutes, length=len(material) + len(decision) + len(attendees))
    db.commit()


def delete_preread(db: Session, user: User, p: Project, rid: int) -> None:
    action = "plan.client_preread_delete"
    _need_manager(db, p, user, action)
    r = db.get(ClientPreread, rid)
    if r is None or r.project_id != p.id:
        raise PlanError(404, "没有这条预读说明")
    db.delete(r)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, meeting=r.meeting)
    db.commit()


# ---- 对外格式 ----

def format_out(db: Session, p: Project) -> dict[str, Any]:
    row = profile(db, p)
    if row is None:
        return {"language": LANGUAGES[0], "co_sign": "", "term_map": [], "updated_by": "", "updated_at": None}
    return {"language": row.language, "co_sign": row.co_sign, "term_map": list(row.term_map or []),
            "updated_by": row.updated_by, "updated_at": row.updated_at.isoformat() if row.updated_at else None}


def cover(p: Project, fmt: dict[str, Any], level: str, today: date | None = None) -> dict[str, Any]:
    """封面预览字段：客户代号、服务、版本页（版本、日期由导出时填，预览给示意）、密级、交付语言、联合署名。"""
    return {"client": p.code, "service": p.service, "language": fmt["language"], "co_sign": fmt["co_sign"],
            "level": level, "date": (today or clock.today()).isoformat(), "version": "v1.0（导出时自动填）",
            "footer": "差距分析、符合性初判与整改建议，不构成测评或认证结论"}


def set_format(db: Session, user: User, p: Project, language: str, co_sign: str, term_map: list[dict]) -> None:
    action = "template.client.format"
    co_sign = (co_sign or "").strip()
    terms = [{"ours": str(t.get("ours", "")).strip(), "theirs": str(t.get("theirs", "")).strip()} for t in term_map]
    if (language not in LANGUAGES or len(co_sign) > 64 or len(terms) > MAX_TERMS
            or any(not t["ours"] or not t["theirs"] or len(t["ours"]) > 32 or len(t["theirs"]) > 32 for t in terms)):
        raise PlanError(422, f"交付语言取 {'、'.join(LANGUAGES)}；联合署名不超过 64 字；术语映射每条我方用词、客户叫法都必填，"
                             f"各不超过 32 字，最多 {MAX_TERMS} 条")
    _need_manager(db, p, user, action)
    _text(db, user, p, action, co_sign, *(f"{t['ours']} {t['theirs']}" for t in terms))
    row = _profile_or_new(db, p)
    row.language, row.co_sign, row.term_map = language, co_sign, terms
    row.updated_by, row.updated_at = user.username, utcnow()
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, language=language,
                 co_sign=bool(co_sign), terms=len(terms))
    db.commit()


def delete_for_project(db: Session, pid: int) -> int:
    n = 0
    for m in (ClientSideTask, ClientPreread, ClientProfile):
        n += db.query(m).filter(m.project_id == pid).delete(synchronize_session=False)
    return n
