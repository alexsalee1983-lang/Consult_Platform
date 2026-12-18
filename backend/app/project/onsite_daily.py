"""六期 A130：驻场日报与会后离线确认表（示意 54 v4 `m2-daily`、`m1-offline`；总成 v2 第 215、221 条）。无新表、无迁移。

驻场日报（daily）：程序按天汇总，不调模型、不落库，驻场期间替代周报，项目组内部看。
- 访谈场次：A106 已保存日程（interview_schedules.sessions）为计划；已访谈 = 访谈纪要 I-xx（A109 结束本场写入，
  occurred_on 为访谈日）。今日 x / y、累计 x / y，另给按日累计线（计划累计 vs 已访累计）和一句结论。
- 新增资料：资料类证据 D-xx 当天新建份数与累计份数；新增冲突：A109 现场冲突进问题清单的刷新事件（issues）当天与累计。
- 还缺资料：A108 资料台账未提供 / 被拦截的项（提供方、约定日期、是否逾期）。明天：日程里下一个访谈日的各场，只写角色不写姓名。
- 待确认项：已确认的会议里仍“待定”、还没经离线确认表处理的项数。

会后离线确认表（offline_*）：只含已确认会议里会上标“待定”的项（会前打“会后确认”的项在会上也落为待定）。
- 导出：复用 A107 交给客户的 Excel 版式（client_excel.build，kind=confirm，包号 MT-<会议号>），每项一行、下拉
  “确认 / 按备注修改 / 仍待定”；严格保护建议值不导出，用占位符。
- 导入：client_excel.read_back 按隐藏编号逐项对上、整份过机密级检测；只返回逐项建议（按建议确认 / 按回填 / 仍待定），
  不落库，顾问逐项核对后再应用。严格保护不收客户回填原文：备注一律丢弃，也不能“按回填”。
- 应用：已确认的会议只读（A167），每项经 meetings.correct() 追加一条更正（挂在该项上，过机密级检测）；
  追加过更正的待定项即视为已处理，不再进离线确认表。
审计只记会议号、条数、计数和哈希，不记建议值、回填和备注原文。

issue 1345“发项目组”（54 v4 f-m2-daily）：推给本项目其他成员的“我的任务”（daily_report 卡，站内，不外发），
project_notices 只记日期、发送人、收件人和已看过的人，日报内容照旧按天现算；收件人打开当天日报即收卡。
同一天再发覆盖收件人并重新提醒。审计只记日期和人数。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..services import guard
from ..core.db import utcnow
from ..models import Evidence, Meeting, MeetingEvent, MeetingItem, Project, ProjectMember, ProjectNotice, User
from . import client_excel, materials, template_kinds
from . import interview_plan as iplan
from . import meetings as mt
from ..core.errors import ServiceError

WEEKDAYS = "一二三四五六日"
CHOICES = {"confirm": "确认", "follow": "按备注修改", "pending": "仍待定"}
CHOICE_OF = {v: k for k, v in CHOICES.items()}
STRICT_HINT = "建议：【严格保护占位符，现场对照工作文件】"
MISSING = ("missing", "blocked")
MAX_MISSING = 10
MAX_DECISIONS = 200


class OfflineError(ServiceError, ValueError):
    pass


def _day(v: date | datetime | None) -> date | None:
    if v is None:
        return None
    return v.date() if isinstance(v, datetime) else v


# ---------- 驻场日报 ----------

def _sessions(db: Session, project: Project) -> list[dict]:
    row = iplan.get_saved(db, project)
    return sorted(row.sessions or [], key=lambda s: (s.get("date", ""), s.get("start", ""))) if row else []


def _interviews(db: Session, project: Project) -> list[Evidence]:
    return list(db.scalars(select(Evidence).where(Evidence.project_id == project.id, Evidence.kind == "interview",
                                                  Evidence.deleted_at.is_(None))))


def series(sessions: list[dict], done_days: list[date]) -> list[dict]:
    """按日累计线：每个计划访谈日的计划累计场次与已访累计场次（纯函数）。"""
    out = []
    for d in sorted({s["date"] for s in sessions}):
        day = date.fromisoformat(d)
        out.append({"date": d, "planned": sum(1 for s in sessions if s["date"] <= d),
                    "done": sum(1 for x in done_days if x <= day)})
    return out


def conclusion(planned: int, done: int, total: int) -> str:
    if not total:
        return "还没有保存访谈日程，先在“访谈准备 › 日程”排好"
    if done >= total:
        return f"{total} 场访谈已全部完成"
    if done < planned:
        return f"累计 {done} / {total} 场，比计划落后 {planned - done} 场，明天补访或改期"
    return f"累计 {done} / {total} 场，按计划推进"


def pending_items(db: Session, project: Project) -> list[tuple[Meeting, MeetingItem]]:
    """已确认会议里仍待定、还没追加过更正的项（离线确认表的条目来源）。"""
    ms = [m for m in mt.list_meetings(db, project) if m.kind != "onsite" and m.status == "confirmed"]
    out: list[tuple[Meeting, MeetingItem]] = []
    for m in ms:
        rows = mt.items(db, m)
        fixed = {r.source for r in rows if r.category == mt.CORRECTION}
        out += [(m, r) for r in rows if r.category != mt.CORRECTION and r.result == "pending" and str(r.id) not in fixed]
    return out


NOTICE_KIND = "daily"


def _notice(db: Session, project: Project, day: date) -> ProjectNotice | None:
    return db.scalar(select(ProjectNotice).where(ProjectNotice.project_id == project.id,
                                                 ProjectNotice.kind == NOTICE_KIND, ProjectNotice.ref == day.isoformat()))


def push(db: Session, user: User, project: Project, day: date) -> dict:
    """发项目组：收件人 = 本项目其他成员；同一天再发覆盖并重新提醒。"""
    names = sorted(set(db.scalars(select(User.username).join(ProjectMember, ProjectMember.user_id == User.id).where(
        ProjectMember.project_id == project.id, User.is_active.is_(True)))) - {user.username})
    row = _notice(db, project, day)
    if row is None:
        row = ProjectNotice(project_id=project.id, kind=NOTICE_KIND, ref=day.isoformat(), sent_by=user.username)
        db.add(row)
    row.sent_by, row.sent_at, row.recipients, row.read_by = user.username, utcnow(), names, []
    db.commit()
    audit.record(db, actor=user.username, action="project.onsite_daily_push", result="allowed",
                 project_code=project.code, day=day.isoformat(), recipients=len(names))
    return {"date": day.isoformat(), "recipients": len(names)}


def mark_read(db: Session, user: User, project: Project, day: date) -> dict | None:
    """当天日报的推送情况；收件人看过即记已读（收“我的任务”卡）。没推过返回 None。"""
    row = _notice(db, project, day)
    if row is None:
        return None
    if user.username in (row.recipients or []) and user.username not in (row.read_by or []):
        row.read_by = [*(row.read_by or []), user.username]
        db.commit()
    return {"sent_by": row.sent_by, "sent_at": row.sent_at.isoformat() if row.sent_at else None,
            "recipients": len(row.recipients or [])}


def unread_for(db: Session, username: str, project_ids: set[int]) -> list[ProjectNotice]:
    """给“我的任务”：本人是收件人、还没看过的日报推送。"""
    if not project_ids:
        return []
    rows = db.scalars(select(ProjectNotice).where(ProjectNotice.project_id.in_(project_ids),
                                                  ProjectNotice.kind == NOTICE_KIND))
    return [r for r in rows if username in (r.recipients or []) and username not in (r.read_by or [])]


def delete_for_project(db: Session, project_id: int) -> int:
    from sqlalchemy import delete

    return db.execute(delete(ProjectNotice).where(ProjectNotice.project_id == project_id)).rowcount or 0


def daily(db: Session, project: Project, day: date) -> dict:
    sessions = _sessions(db, project)
    iv = _interviews(db, project)
    done_days = [d for d in (_day(e.occurred_on) for e in iv) if d is not None]
    today_s = [s for s in sessions if s.get("date") == day.isoformat()]
    roles_today = {e.interviewee_role for e in iv if _day(e.occurred_on) == day}
    planned = sum(1 for s in sessions if s.get("date", "") <= day.isoformat())
    done = sum(1 for d in done_days if d <= day)
    nxt = next((s["date"] for s in sessions if s.get("date", "") > day.isoformat()), "")

    docs = [e for e in db.scalars(select(Evidence).where(Evidence.project_id == project.id, Evidence.kind == "document",
                                                          Evidence.deleted_at.is_(None), Evidence.excluded_at.is_(None)))]
    issues = list(db.scalars(select(MeetingEvent).join(Meeting, Meeting.id == MeetingEvent.meeting_id).where(
        MeetingEvent.project_id == project.id, MeetingEvent.target == "issues", Meeting.kind == "onsite")))
    led = materials.ledger(db, project, day)
    miss = [r for r in led["items"] if r["status"] in MISSING]
    pend = pending_items(db, project)
    by_meeting: dict[int, dict] = {}
    for m, _ in pend:
        by_meeting.setdefault(m.id, {"meeting_id": m.id, "kind": m.kind, "kind_name": mt.KINDS.get(m.kind, m.kind),
                                     "count": 0})["count"] += 1
    return {
        "date": day.isoformat(), "weekday": f"周{WEEKDAYS[day.weekday()]}",
        "prev": (day - timedelta(days=1)).isoformat(), "next": (day + timedelta(days=1)).isoformat(),
        "interviews": {"today_done": sum(1 for s in today_s if s.get("role") in roles_today), "today_total": len(today_s),
                       "done": done, "planned": planned, "total": len(sessions)},
        "series": series(sessions, done_days),
        "conclusion": conclusion(planned, done, len(sessions)),
        "materials": {"today": sum(1 for e in docs if _day(e.created_at) == day),
                      "total": sum(1 for e in docs if (_day(e.created_at) or day) <= day)},
        "conflicts": {"today": sum(1 for x in issues if _day(x.created_at) == day),
                      "total": sum(1 for x in issues if (_day(x.created_at) or day) <= day)},
        "missing": {"count": len(miss), "overdue": sum(1 for r in miss if r["overdue"]),
                    "items": [{"name": r["name"], "provider": r["provider"], "due_on": r["due_on"],
                               "overdue": r["overdue"], "status_name": r["status_name"]} for r in miss[:MAX_MISSING]]},
        "tomorrow": {"date": nxt, "sessions": [{"start": s.get("start", ""), "end": s.get("end", ""), "role": s.get("role", "")}
                                               for s in sessions if nxt and s.get("date") == nxt]},
        "pending_confirm": {"count": len(pend), "meetings": list(by_meeting.values())},
    }


# ---------- 会后离线确认表 ----------

def _confirmed(m: Meeting) -> None:
    if m.kind == "onsite":
        raise OfflineError(409, "现场访谈记录没有离线确认表")
    if m.status != "confirmed":
        raise OfflineError(409, "会议回流确认后才出离线确认表；会上还能直接点选")


def _rows(db: Session, project: Project, m: Meeting) -> list[MeetingItem]:
    _confirmed(m)
    return [r for mm, r in pending_items(db, project) if mm.id == m.id]


def _code(r: MeetingItem) -> str:
    return f"C-{r.id}"


def _strict(project: Project) -> bool:
    return project.tier == "strict"


def excel_items(project: Project, rows: list[MeetingItem]) -> list[client_excel.Item]:
    strict = _strict(project)
    return [client_excel.Item(code=_code(r), domain=mt.CATEGORIES.get(r.category, "其他"), text=r.label,
                              choices=[v for k, v in CHOICES.items() if k != "confirm" or r.suggested],   # 无建议值不给“确认”
                              hint=STRICT_HINT if strict else (f"建议：{r.suggested}" if r.suggested else "建议：（会上未给建议值）"))
            for r in rows]


def _pack(m: Meeting) -> str:
    return f"MT-{m.id}"


def offline_view(db: Session, project: Project, m: Meeting) -> dict:
    rows = _rows(db, project, m)
    strict = _strict(project)
    return {"meeting_id": m.id, "kind_name": mt.KINDS.get(m.kind, m.kind), "strict": strict,
            "items": [{"id": r.id, "code": _code(r), "category": r.category,
                       "category_name": mt.CATEGORIES.get(r.category, ""), "label": r.label,
                       "suggested": "" if strict else r.suggested, "impact": mt.impact(r.category), "ref": mt.ref(m.kind, r.category, r.key)} for r in rows]}


def offline_export(db: Session, user: User, project: Project, m: Meeting) -> tuple[str, bytes]:
    rows = _rows(db, project, m)
    if not rows:
        raise OfflineError(409, "这场会没有待定项，不用出离线确认表")
    its = excel_items(project, rows)
    tpl = template_kinds.render(db, "offline_form", {"客户名": project.code}, project.code, user.username)   # A233
    data = client_excel.build("confirm", _pack(m), project.code, its, heading=tpl["title"],
                              footer=(tpl["level"], tpl["footer"], tpl["revision"]))
    audit.record(db, actor=user.username, action="meeting.offline_export", result="ok", project_code=project.code,
                 meeting=m.id, items=len(its), items_hash=client_excel.items_hash(its), template=tpl.version or 0)
    db.commit()
    return f"{project.code}-{mt.KINDS.get(m.kind, m.kind)}-离线确认表.xlsx", data


def proposal(answer: str, note: str, strict: bool, has_suggestion: bool = True) -> str:
    """客户回填 → 建议处理（纯函数）：选“确认”按建议确认（会上没给建议值的仍待定）；选“按备注修改”且写了备注按回填（严格保护不收回填，留待定）；其余仍待定。"""
    key = CHOICE_OF.get(answer.strip(), "")
    if key == "confirm" and has_suggestion:
        return "confirm"
    if key == "follow" and note.strip() and not strict:
        return "follow"
    return "pending"


def offline_import(db: Session, user: User, project: Project, m: Meeting, data: bytes) -> dict:
    rows = _rows(db, project, m)
    its = excel_items(project, rows)
    try:
        rb = client_excel.read_back(data, its)
    except client_excel.ClientExcelError as e:
        audit.record(db, actor=user.username, action="meeting.offline_import", result="blocked",
                     project_code=project.code, meeting=m.id, reason="guard" if e.status == 422 else "format")
        db.commit()
        raise OfflineError(e.status, e.detail) from e
    if rb.kind != "confirm" or rb.pack != _pack(m):
        raise OfflineError(422, "不是这场会的离线确认表，请导入本页下载的那份")
    strict = _strict(project)
    by_code = {_code(r): r for r in rows}
    out = []
    for a in rb.answers:
        r = by_code[a["code"]]
        note = "" if strict else a["note"]
        out.append({"item_id": r.id, "code": a["code"], "label": r.label, "category_name": mt.CATEGORIES.get(r.category, ""),
                    "suggested": "" if strict else r.suggested, "has_suggestion": bool(r.suggested), "answer": a["value"], "note": note,
                    "proposal": proposal(a["value"], a["note"], strict, bool(r.suggested)), "text_changed": a["text_changed"],
                    "impact": mt.impact(r.category), "ref": mt.ref(m.kind, r.category, r.key)})
    counts = {k: sum(1 for x in out if x["proposal"] == k) for k in CHOICES}
    audit.record(db, actor=user.username, action="meeting.offline_import", result="ok", project_code=project.code,
                 meeting=m.id, items=len(out), missing=len(rb.missing), added=len(rb.added),
                 stale=rb.items_hash != client_excel.items_hash(its), **counts)
    db.commit()
    return {"meeting_id": m.id, "strict": strict, "items": out, "counts": counts,
            "missing": [by_code[c].label for c in rb.missing if c in by_code], "added": len(rb.added)}


def offline_apply(db: Session, user: User, project: Project, m: Meeting, decisions: list[dict]) -> dict:
    rows = {r.id: r for r in _rows(db, project, m)}
    if len(decisions) > MAX_DECISIONS:
        raise OfflineError(422, f"一次最多应用 {MAX_DECISIONS} 项")
    plan: list[tuple[MeetingItem, str]] = []
    seen: set[int] = set()
    for d in decisions:
        iid = int(d.get("item_id") or 0)
        if iid in seen:
            raise OfflineError(422, "同一确认项重复提交，每项只能选一种处理")
        seen.add(iid)
        r = rows.get(iid)
        if r is None:
            raise OfflineError(404, "确认项不存在或已处理")
        choice, value = str(d.get("choice", "")), str(d.get("value") or "").strip()
        if choice not in CHOICES:
            raise OfflineError(422, "只能选：按建议确认 / 按回填 / 仍待定")
        if choice == "follow":
            if _strict(project):
                raise OfflineError(422, "严格保护不收客户回填原文，只能按建议确认或仍待定")
            if not value:
                raise OfflineError(422, f"“{r.label}”按回填须写改后内容")
            plan.append((r, f"离线确认：按客户回填改为 {value}"))
        elif choice == "confirm":
            if not r.suggested:
                raise OfflineError(422, f"“{r.label}”会上没给建议值，不能按建议确认，请按回填或仍待定")
            plan.append((r, "离线确认：按建议确认"))
    for r, text in plan:                       # 全部预检通过再写，避免中途命中导致部分应用
        if len(text) > mt.MAX_VALUE:
            raise OfflineError(422, f"“{r.label}”：更正内容不超过 {mt.MAX_VALUE} 字")
        if guard.check(text).blocked:
            audit.record(db, actor=user.username, action="meeting.offline_apply", result="blocked",
                         project_code=project.code, meeting=m.id, reason="guard")
            db.commit()
            raise OfflineError(422, f"“{r.label}”：更正内容命中机密级检测，本次未应用任何项（勿填口令、密钥、IP 规划、个人信息样本）")
    applied = 0
    for r, text in plan:
        try:
            mt.correct(db, user, project, m, text, r.id)
        except mt.MeetingError as e:
            raise OfflineError(e.status, f"“{r.label}”：{e.detail}") from e
        applied += 1
    audit.record(db, actor=user.username, action="meeting.offline_apply", result="ok", project_code=project.code,
                 meeting=m.id, applied=applied, kept=len(decisions) - applied)
    db.commit()
    return {"applied": applied, "kept": len(decisions) - applied, "left": len(_rows(db, project, m))}
