"""六期 A106：调研准备 · 访谈提纲（一角色一卡）与日程自动排（docs/项目交付整体框架.md v0.3 ⑥，联动第 7 条）。无新表、现算。

- 提纲：按受访角色一角色一张卡（目的、主问题、追问、现场要看、重点深挖）。角色来自产品 inputs.personas（C21）
  加现场议程（agenda.build）里出现的角色；题目分段直接取现场议程：议程段 → 主问题，快速确认段 → 追问，补问段 → 现场要看，
  关键控制项和跨角色矛盾 → 重点深挖。启动会新增的角色（A103 回流的受访名单）按最相近的模板角色派生（标 derived_from）。
- 日程：受访名单 × 现场窗口 × 不可用时段 × 先管理后执行，纯程序贪心排：工作日上午 / 下午两段，每场时长取角色模板 minutes
  （缺省 60）加 15 分钟间隔；排不下的列 unscheduled 并写原因。
- 入参从 A103 启动会回流取（inputs_from_meeting）：现场窗口、客户不可用时段、受访角色与人员，解析不了的原样列 unparsed 给顾问补。
- 保存（interview_schedules，迁移 0084）：顾问拖动后保存，与自动排基线对比的挪动 / 新增 / 删除计数作为 B73 候选记审计；
  一键发客户接口人确认（status sent），客户确认后回填主计划（plan_entries 给 A100 主计划 / A122 消费）；确认后再改回到草稿重新发。
- 场次覆盖检查（#1297）：每张提纲卡算访谈问题对该角色待办控制项的覆盖（关键控制项全覆盖且比例不低于 COVERAGE_MIN
  才算够）；日程按场对照，覆盖够的场自动通过，只把覆盖不足的场次推给人看。
- 导出访谈计划与提纲 Word（利旧 export 的模板与版式）：一、访谈日程；二、访谈提纲按角色分节。
不调模型；审计只记人数、场数、改动计数，不记姓名和题面。
"""
from __future__ import annotations

import difflib
import io
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.yamlx import yaml_load

from ..agents.knowledge import product_code
from ..core import audit
from ..core.db import utcnow
from ..models import InterviewSchedule, Meeting, MeetingItem, Project, User
from ..products.config import catalog_dir
from ..services import guard, rule_set
from ..core.errors import ServiceError, check_rev

DEFAULT_MINUTES = 60
GAP_MINUTES = 15
HALF_DAYS = ((time(9, 0), time(12, 0)), (time(14, 0), time(17, 30)))
MANAGER_WORDS = ("负责人", "管理层", "主管", "经理", "总监", "领导", "主任", "CISO", "CIO")
MAX_MAIN = 8
COVERAGE_MIN = 0.8      # #1297：提纲问到的控制项占角色待办控制项的比例下限；关键控制项一个不漏
MAX_MISSING = 20


class PlanError(ValueError):
    pass


def _persona_rows(project: Project) -> list[dict]:
    code = product_code(project.service)
    path = catalog_dir() / "products" / f"{code.lower()}.yaml"
    if not code or not path.is_file():
        return []
    data = yaml_load(Path(path).read_text(encoding="utf-8")) or {}
    raw = (data.get("inputs") or {}).get("personas") if isinstance(data, dict) else None
    return [{"role": str(p["role"]).strip(), "focus": [str(f) for f in p.get("focus") or []],
             "minutes": int(p.get("minutes") or DEFAULT_MINUTES)}
            for p in raw or [] if isinstance(p, dict) and str(p.get("role", "")).strip()]


def is_manager(role: str) -> bool:
    return any(w in role for w in MANAGER_WORDS)


def nearest(role: str, templates: list[str]) -> str | None:
    """启动会新增角色找最相近的模板角色：同为管理 / 执行优先，再按字面相似度。"""
    if not templates:
        return None
    same = [t for t in templates if is_manager(t) == is_manager(role)] or templates
    return max(same, key=lambda t: difflib.SequenceMatcher(None, role, t).ratio())


def _texts(items: list[dict]) -> list[dict]:
    return [{"qid": i["qid"], "text": i["text"], "key_control": bool(i.get("key_control"))} for i in items]


def outline(db, project: Project, extra_roles: list[str] | None = None) -> dict:
    from . import agenda  # 延迟导入：agenda 依赖 survey，测试里可单独用本模块的纯函数
    plan = agenda.build(db, project)
    rows = {p["role"]: p for p in _persona_rows(project)}
    by_role = {r["role"]: r for r in plan["roles"]}
    roles = list(dict.fromkeys([*rows, *(r for r in by_role if r != agenda.UNASSIGNED)]))
    cards: list[dict] = []
    for role in roles:
        cards.append(_card(role, rows.get(role), by_role.get(role)))
    for role in dict.fromkeys(r.strip() for r in extra_roles or [] if r and r.strip()):
        if role in roles:
            continue
        base = nearest(role, roles)
        card = _card(role, rows.get(base or ""), by_role.get(base or ""))
        card["derived_from"] = base
        cards.append(card)
    cards.sort(key=lambda c: (not c["manager"],))
    return {"cards": cards, "counts": {"roles": len(cards), "derived": sum(1 for c in cards if c.get("derived_from")),
                                       "insufficient": sum(1 for c in cards if not c["coverage"]["ok"])}}


def _card(role: str, persona: dict | None, items: dict | None) -> dict:
    focus = (persona or {}).get("focus") or []
    items = items or {"agenda": [], "quick_confirm": [], "followup": []}
    main = sorted(items["agenda"], key=lambda i: not i.get("key_control"))
    deep = [i for i in items["agenda"] + items["followup"] if i.get("key_control") or i.get("reason") == "conflict"]
    purpose = f"了解{'、'.join(focus)}的现状与差距" if focus else "了解该角色职责范围内的现状与差距"
    card = {"role": role, "manager": is_manager(role), "minutes": (persona or {}).get("minutes", DEFAULT_MINUTES),
            "purpose": purpose, "main": _texts(main[:MAX_MAIN]), "followup": _texts(items["quick_confirm"]),
            "observe": _texts(items["followup"]), "deep_dive": _texts(deep), "derived_from": None}
    card["coverage"] = coverage(items, card)
    return card


def coverage(items: dict, card: dict) -> dict:
    """#1297：访谈问题对控制项的覆盖。待办控制项 = 角色议程三段里的控制项（去重，缺控制项按题号）；
    问到 = 提纲各段题目所属的控制项。关键控制项全问到且比例不低于 COVERAGE_MIN 才算够。"""
    need: dict[str, bool] = {}
    for sec in ("agenda", "quick_confirm", "followup"):
        for i in items.get(sec) or []:
            c = str(i.get("control") or i["qid"])
            need[c] = need.get(c, False) or bool(i.get("key_control"))
    asked = {q["qid"] for k, _ in _SECTIONS for q in card[k]}
    covered = {str(i.get("control") or i["qid"]) for sec in ("agenda", "quick_confirm", "followup")
               for i in items.get(sec) or [] if i["qid"] in asked}
    missing = [c for c in need if c not in covered]
    missing_key = [c for c in missing if need[c]]
    ratio = round(len(need.keys() & covered) / len(need), 3) if need else 0.0
    if not need:
        reason = "提纲没有待问的控制项，看这场是否还要访谈"
    elif missing_key:
        reason = f"关键控制项没问到 {len(missing_key)} 个"
    elif ratio < COVERAGE_MIN:
        reason = f"控制项覆盖 {round(ratio * 100)}%，低于 {round(COVERAGE_MIN * 100)}%"
    else:
        reason = ""
    return {"ok": not reason, "controls": len(need), "covered": len(need.keys() & covered), "ratio": ratio,
            "missing": missing[:MAX_MISSING], "missing_key": missing_key[:MAX_MISSING], "reason": reason}


def review(cards: list[dict], sessions: list[dict]) -> dict:
    """#1297：日程按场对照提纲覆盖。覆盖够的场自动通过，只返回覆盖不足的场次给人看。"""
    by_role = {c["role"]: c.get("coverage") or {} for c in cards}
    to_review: list[dict] = []
    for s in sessions:
        cov = by_role.get(s["role"])
        if cov is None:
            cov = {"reason": "没有该角色的访谈提纲", "missing": [], "missing_key": []}
        if cov.get("ok"):
            continue
        to_review.append({**{k: s[k] for k in ("name", "role", "date", "start", "end")}, "reason": cov["reason"],
                          "missing": cov.get("missing", []), "missing_key": cov.get("missing_key", [])})
    return {"to_review": to_review, "counts": {"sessions": len(sessions), "auto_passed": len(sessions) - len(to_review),
                                               "to_review": len(to_review)}}


def review_saved(db: Session, project: Project, row: InterviewSchedule | None) -> dict:
    sessions = (row.sessions if row else []) or []
    cards = outline(db, project, [s["role"] for s in sessions])["cards"] if sessions else []
    return review(cards, sessions)


def _d(v: str | date) -> date:
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v))
    except ValueError as e:
        raise PlanError(f"日期格式不对：{v}") from e


def _blocked(day: date, ranges: list[tuple[date, date]]) -> bool:
    return any(a <= day <= b for a, b in ranges)


def schedule(people: list[dict], window: dict, blackout: list[dict] | None = None,
             unavailable: list[dict] | None = None, minutes: dict[str, int] | None = None,
             daily_max: int | None = None) -> dict:
    """纯程序排日程。people: [{name, role}]；window: {start, end}；blackout: [{start, end}]（全员不可用）；
    unavailable: [{name, date}]（个人某天不可用）；minutes: 角色 → 时长。先管理后执行，同级按名单顺序，最早可用时段。
    daily_max：每日现场场次上限（#1525 交付规则，含客户排期上限），排满的日子不再加场；None 不限。"""
    start, end = _d(window.get("start", "")), _d(window.get("end", ""))
    if end < start:
        raise PlanError("现场窗口结束早于开始")
    if (end - start).days > 92:
        raise PlanError("现场窗口超过三个月")
    ranges = [(_d(b["start"]), _d(b.get("end") or b["start"])) for b in blackout or []]
    off: dict[str, set[date]] = {}
    for u in unavailable or []:
        off.setdefault(str(u.get("name", "")), set()).add(_d(u["date"]))
    minutes = minutes or {}
    days = [start + timedelta(n) for n in range((end - start).days + 1)]
    days = [d for d in days if d.weekday() < 5 and not _blocked(d, ranges)]
    cursor = {(d, i): datetime.combine(d, h[0]) for d in days for i, h in enumerate(HALF_DAYS)}
    order = sorted(enumerate(people), key=lambda x: (not is_manager(str(x[1].get("role", ""))), x[0]))
    sessions: list[dict] = []
    unscheduled: list[dict] = []
    per_day: dict[date, int] = {}
    for _, p in order:
        name, role = str(p.get("name", "")).strip(), str(p.get("role", "")).strip()
        need = timedelta(minutes=int(minutes.get(role, DEFAULT_MINUTES)))
        placed = False
        for (d, i), at in sorted(cursor.items()):
            if d in off.get(name, set()) or (daily_max is not None and per_day.get(d, 0) >= daily_max):
                continue
            if at + need <= datetime.combine(d, HALF_DAYS[i][1]):
                sessions.append({"name": name, "role": role, "date": d.isoformat(),
                                 "start": at.strftime("%H:%M"), "end": (at + need).strftime("%H:%M")})
                cursor[(d, i)] = at + need + timedelta(minutes=GAP_MINUTES)
                per_day[d] = per_day.get(d, 0) + 1
                placed = True
                break
        if not placed:
            unscheduled.append({"name": name, "role": role,
                                "reason": "现场窗口内没有可用工作日" if not days else "现场窗口内时段已排满（含每日场次上限）或本人都不可用"})
    sessions.sort(key=lambda s: (s["date"], s["start"]))
    return {"sessions": sessions, "unscheduled": unscheduled,
            "counts": {"people": len(people), "sessions": len(sessions), "unscheduled": len(unscheduled),
                       "days": len({s["date"] for s in sessions})}}


def schedule_for(project: Project, body: dict) -> dict:
    """接口用：时长取产品角色模板；新增角色按相近模板。"""
    rows = {p["role"]: p["minutes"] for p in _persona_rows(project)}
    mins = dict(rows)
    for p in body.get("people") or []:
        role = str(p.get("role", "")).strip()
        if role and role not in mins:
            base = nearest(role, list(rows))
            mins[role] = rows.get(base or "", DEFAULT_MINUTES)
    return schedule(body.get("people") or [], body.get("window") or {}, body.get("blackout"),
                    body.get("unavailable"), mins, rule_set.delivery_value(rule_set.ONSITE_DAILY_MAX_KEY))


# ---- 入参从 A103 启动会回流取 ----
_DATE = re.compile(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})")
_LINES = re.compile(r"[;；\n]+")
_ITEMS = re.compile(r"[、，,]+")
_PAIR = re.compile(r"^(.+?)\s*[（(]\s*(.+?)\s*[)）]$")
_ROLE_NAMES = re.compile(r"^(.+?)\s*[:：]\s*(.+)$")


def parse_dates(text: str) -> list[str]:
    out: list[str] = []
    for y, m, d in _DATE.findall(text or ""):
        try:
            out.append(date(int(y), int(m), int(d)).isoformat())
        except ValueError:
            continue
    return out


def parse_ranges(text: str) -> list[dict]:
    """一段一个时段：段内一个日期为单日，两个以上取首尾。"""
    out = []
    for seg in _LINES.split(text or ""):
        for part in _ITEMS.split(seg):
            ds = parse_dates(part)
            if ds:
                out.append({"start": ds[0], "end": ds[-1]})
    return out


def parse_people(text: str) -> tuple[list[dict], list[str]]:
    """“姓名（角色）、姓名（角色）”或“角色：姓名 姓名”；都不是的原样列 unparsed。"""
    people: list[dict] = []
    unparsed: list[str] = []
    for line in (x.strip() for x in _LINES.split(text or "")):
        if not line:
            continue
        rn = _ROLE_NAMES.match(line)
        if rn and not _PAIR.match(line):
            role = rn.group(1).strip()
            people += [{"name": n, "role": role} for n in re.split(r"[、，,\s]+", rn.group(2)) if n.strip()]
            continue
        for part in (x.strip() for x in _ITEMS.split(line)):
            m = _PAIR.match(part) if part else None
            if m:
                people.append({"name": m.group(1).strip()[:40], "role": m.group(2).strip()[:40]})
            elif part:
                unparsed.append(part)
    return people, unparsed


def inputs_from_meeting(db: Session, project: Project) -> dict:
    """最近一次已确认的启动会回流 → 排日程入参。没有回流时各项为空。"""
    from .meetings import _final

    m = db.scalar(select(Meeting).where(Meeting.project_id == project.id, Meeting.kind == "kickoff",
                                        Meeting.status == "confirmed").order_by(Meeting.id.desc()))
    out: dict = {"meeting_id": None, "window": None, "blackout": [], "people": [], "unparsed": []}
    if m is None:
        return out
    vals = {i.key: _final(i) for i in db.scalars(select(MeetingItem).where(MeetingItem.meeting_id == m.id))
            if i.result in ("confirm", "change")}
    ds = parse_dates(vals.get("onsite_window", ""))
    people, unparsed = parse_people(vals.get("interviewees", ""))
    out.update(meeting_id=m.id, window={"start": ds[0], "end": ds[-1]} if ds else None,
               blackout=parse_ranges(vals.get("blackout", "")), people=people, unparsed=unparsed)
    return out


# ---- 保存、发客户确认、确认回填 ----
STATUSES = {"draft": "草稿", "sent": "已发客户接口人确认", "confirmed": "客户已确认，已回填主计划"}
_HM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_SESSIONS = 300


def _clean(sessions: list[dict]) -> list[dict]:
    if len(sessions) > MAX_SESSIONS:
        raise PlanError(f"日程超过 {MAX_SESSIONS} 场")
    out = []
    for s in sessions:
        name, role = str(s.get("name", "")).strip()[:40], str(s.get("role", "")).strip()[:40]
        d, a, b = _d(s.get("date", "")), str(s.get("start", "")), str(s.get("end", ""))
        if not name or not role:
            raise PlanError("每场都要有受访人和角色")
        if not _HM.match(a) or not _HM.match(b) or b <= a:
            raise PlanError(f"{d.isoformat()} 的时间不对：{a}～{b}")
        out.append({"name": name, "role": role, "date": d.isoformat(), "start": a, "end": b})
    out.sort(key=lambda x: (x["date"], x["start"]))
    return out


def diff_counts(auto: list[dict], sessions: list[dict]) -> dict[str, int]:
    """与自动排基线对比（按受访人 + 角色）：挪动、新增、删除场数。B73 候选只用计数。"""
    def key(s: dict) -> tuple[str, str]:
        return str(s.get("name", "")), str(s.get("role", ""))

    def slot(s: dict) -> tuple[str, str, str]:
        return str(s.get("date", "")), str(s.get("start", "")), str(s.get("end", ""))

    a, b = {key(s): slot(s) for s in auto}, {key(s): slot(s) for s in sessions}
    return {"moved": sum(1 for k in a.keys() & b.keys() if a[k] != b[k]),
            "added": len(b.keys() - a.keys()), "removed": len(a.keys() - b.keys())}


def get_saved(db: Session, project: Project) -> InterviewSchedule | None:
    return db.scalar(select(InterviewSchedule).where(InterviewSchedule.project_id == project.id))


def saved_out(row: InterviewSchedule | None) -> dict | None:
    if row is None:
        return None
    return {"rev": row.rev or 0, "status": row.status, "status_name": STATUSES.get(row.status, row.status), "sessions": row.sessions,
            "auto": row.auto, "changes": diff_counts(row.auto or [], row.sessions or []),
            "updated_by": row.updated_by, "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            "sent_by": row.sent_by, "sent_at": row.sent_at.isoformat() if row.sent_at else None,
            "confirmed_by": row.confirmed_by,
            "confirmed_at": row.confirmed_at.isoformat() if row.confirmed_at else None,
            "last_export": row.exported or None}


class FlowError(ServiceError):
    pass


def save(db: Session, user: User, project: Project, sessions: list[dict], auto: list[dict] | None = None,
         base_rev: int | None = None) -> dict:
    """保存顾问拖动后的日程。带 auto 表示刚重新自动排过，替换基线；已发 / 已确认后有改动回到草稿，要重新发。"""
    cleaned = _clean(sessions)
    row = get_saved(db, project)
    check_rev("访谈日程", (row.rev or 0) if row else 0, base_rev)   # A199
    if row is None:
        row = InterviewSchedule(project_id=project.id, auto=[], sessions=[], status="draft")
        db.add(row)
    if auto is not None:
        row.auto = _clean(auto)
    if cleaned != (row.sessions or []) and row.status != "draft":
        row.status, row.sent_by, row.sent_at, row.confirmed_by, row.confirmed_at = "draft", "", None, "", None
    row.sessions, row.updated_by, row.updated_at = cleaned, user.username, utcnow()
    row.rev = (row.rev or 0) + 1
    changes = diff_counts(row.auto or [], cleaned)
    audit.record(db, actor=user.username, action="survey.interview_save", result="ok", project_code=project.code,
                 sessions=len(cleaned), b73_candidate=any(changes.values()), **changes)   # B73 候选：只记计数
    db.commit()
    db.refresh(row)
    return saved_out(row) or {}


def send(db: Session, user: User, project: Project) -> dict:
    row = get_saved(db, project)
    if row is None or not row.sessions:
        raise FlowError(409, "先保存日程再发客户接口人确认")
    if row.status == "confirmed":
        raise FlowError(409, "客户已确认这版日程；要改先改日程再重新发")
    row.status, row.sent_by, row.sent_at = "sent", user.username, utcnow()
    rv = review_saved(db, project, row)["counts"]
    audit.record(db, actor=user.username, action="survey.interview_send", result="ok", project_code=project.code,
                 sessions=len(row.sessions), coverage_auto_passed=rv["auto_passed"], coverage_to_review=rv["to_review"])
    db.commit()
    db.refresh(row)
    return saved_out(row) or {}


def confirm(db: Session, user: User, project: Project, sessions: list[dict] | None = None) -> dict:
    """登记客户接口人已确认（客户回复里有调整的随 sessions 一并带上），确认后回填主计划。"""
    row = get_saved(db, project)
    if row is None or row.status != "sent":
        raise FlowError(409, "日程还没发客户接口人确认")
    changes = {"moved": 0, "added": 0, "removed": 0}
    if sessions is not None:
        cleaned = _clean(sessions)
        changes = diff_counts(row.sessions or [], cleaned)
        row.sessions = cleaned
    row.status, row.confirmed_by, row.confirmed_at = "confirmed", user.username, utcnow()
    audit.record(db, actor=user.username, action="survey.interview_confirm", result="ok", project_code=project.code,
                 sessions=len(row.sessions), client_changes=sum(changes.values()))
    db.commit()
    db.refresh(row)
    return saved_out(row) or {}


def plan_entries(db: Session, project: Project) -> list[dict]:
    """回填主计划：客户确认后的日程按场给 A100 主计划 / A122 读；未确认返回空。"""
    row = get_saved(db, project)
    if row is None or row.status != "confirmed":
        return []
    return [{"kind": "interview", "date": s["date"], "start": s["start"], "end": s["end"],
             "title": f"访谈：{s['role']}", "who": s["name"]} for s in row.sessions]


def delete_for_project(db: Session, project_id: int) -> int:
    return db.execute(delete(InterviewSchedule).where(InterviewSchedule.project_id == project_id)).rowcount or 0


# ---- issue 1825（总成 5.13.2）：日程“导出给客户确认”= 下载 + 外发登记 ----
SCHEDULE_HEAD = ("日期", "时间", "部门", "议题", "参与角色")
SCHEDULE_FORMATS = ("docx", "xlsx")


def _dept_of(role: str, depts: list[str]) -> str:
    """角色名与部门名互相包含即算该部门（与前端 PrepCalDist.inDept 同口径）；对不上写“—”。"""
    return next((d for d in depts if d and (d in role or role in d)), "—")


def schedule_rows(db: Session, project: Project) -> list[tuple[str, ...]]:
    """给客户确认的日程行：只含时间、部门、议题、参与角色，不含受访人姓名和提纲题面。"""
    from . import source_map

    row = get_saved(db, project)
    sessions = (row.sessions if row else []) or []
    depts = [str(d.get("name", "")) for d in source_map.departments(db, project) if d.get("active", True)]
    purpose = {c["role"]: c["purpose"] for c in outline(db, project, [s["role"] for s in sessions])["cards"]}
    return [(s["date"], f"{s['start']}～{s['end']}", _dept_of(s["role"], depts), purpose.get(s["role"], "访谈"), s["role"])
            for s in sessions]


def _schedule_docx(project: Project, status: str, rows: list[tuple[str, ...]]) -> bytes:
    from . import export

    doc, kind = export._load_template()
    if kind == "builtin":
        export._cover(doc, "调研日程（请客户确认）", [project.code, status])
    doc.add_paragraph("调研日程", style="Heading 1")
    t = doc.add_table(rows=1, cols=len(SCHEDULE_HEAD))
    for c, h in zip(t.rows[0].cells, SCHEDULE_HEAD, strict=True):
        c.text = h
    for r in rows:
        for c, v in zip(t.add_row().cells, r, strict=True):
            c.text = export._xml_safe(v)
    doc.add_paragraph("请核对时间与参与角色，如需调整请回复项目组。")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _schedule_xlsx(rows: list[tuple[str, ...]]) -> bytes:
    import xlsxwriter

    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    ws = wb.add_worksheet("调研日程")
    for i, r in enumerate([SCHEDULE_HEAD, *rows]):
        ws.write_row(i, 0, r)
    ws.set_column(0, 4, 18)
    wb.close()
    return buf.getvalue()


def download_schedule(db: Session, user: User, project: Project, fmt: str = "docx") -> tuple[bytes, str]:
    """出给客户确认的日程文件，先过 guard；外发登记由接口调 client_files.register（审计只记长度与哈希）。"""
    import hashlib

    if fmt not in SCHEDULE_FORMATS:
        raise PlanError("格式只支持 docx 或 xlsx")
    row = get_saved(db, project)
    if row is None or not row.sessions:
        raise FlowError(409, "先保存日程再下载")
    rows = schedule_rows(db, project)
    if guard.check("\n".join("\t".join(r) for r in rows)).blocked:
        raise FlowError(422, "日程内容命中机密级检测，不能外发；请改角色或议题后再下载")
    data = _schedule_docx(project, STATUSES.get(row.status, ""), rows) if fmt == "docx" else _schedule_xlsx(rows)
    row.exported = {"rev": row.rev or 0, "sessions": [dict(s) for s in row.sessions]}   # issue 2433：上次外发版本，供改期通知
    audit.record(db, actor=user.username, action="survey.interview_download", result="ok", project_code=project.code,
                 fmt=fmt, rev=row.rev or 0, sessions=len(rows), size=len(data),
                 sha256=hashlib.sha256(data).hexdigest()[:16])
    db.commit()
    return data, f"{project.code}-调研日程-v{row.rev or 0}.{fmt}"


# ---- 导出访谈计划与提纲 Word（利旧 export 的模板、封面、页眉页脚） ----
_SECTIONS = (("main", "主问题"), ("followup", "追问"), ("observe", "现场要看"), ("deep_dive", "重点深挖"))


def export_docx(db: Session, user: User, project: Project) -> tuple[bytes, str]:
    data, roles, n = build_docx(db, project)
    audit.record(db, actor=user.username, action="survey.interview_export", result="ok", project_code=project.code,
                 roles=roles, sessions=n)
    db.commit()
    return data, f"{project.code}-访谈计划与提纲.docx"


def build_docx(db: Session, project: Project) -> tuple[bytes, int, int]:
    """访谈计划与提纲 Word 本体（不记审计）：返回 (文件, 角色数, 场次数)。D10 离线修改对照也用它。"""
    from . import export

    row = get_saved(db, project)
    sessions = (row.sessions if row else []) or []
    cards = outline(db, project, [s["role"] for s in sessions])["cards"]
    used = {s["role"] for s in sessions}
    if used:
        cards = [c for c in cards if c["role"] in used] or cards
    doc, kind = export._load_template()
    status = STATUSES.get(row.status, "") if row else "未保存日程"
    if kind == "builtin":
        export._cover(doc, "访谈计划与提纲", [project.code, status])
    safe = export._xml_safe
    doc.add_paragraph("一、访谈日程", style="Heading 1")
    if sessions:
        t = doc.add_table(rows=1, cols=4)
        for c, h in zip(t.rows[0].cells, ("日期", "时间", "受访人", "角色"), strict=True):
            c.text = h
        for s in sessions:
            cells = t.add_row().cells
            for c, v in zip(cells, (s["date"], f"{s['start']}～{s['end']}", s["name"], s["role"]), strict=True):
                c.text = safe(v)
    else:
        doc.add_paragraph("尚未保存访谈日程。")
    doc.add_paragraph("二、访谈提纲（按角色）", style="Heading 1")
    for n, c in enumerate(cards, 1):
        doc.add_paragraph(safe(f"{n}. {c['role']}"), style="Heading 2")
        if c.get("derived_from"):
            doc.add_paragraph(safe(f"本角色提纲参照“{c['derived_from']}”派生，现场按实际职责增删。"))
        doc.add_paragraph(safe(f"时长：约 {c['minutes']} 分钟。目的：{c['purpose']}。"))
        for key, title in _SECTIONS:
            if not c[key]:
                continue
            doc.add_paragraph(title, style="Heading 3")
            for q in c[key]:
                doc.add_paragraph(safe(q["text"] + ("（关键控制项）" if q["key_control"] else "")),
                                  style="List Number")
    export._mark_pages(doc, row is None or row.status != "confirmed", f"{project.code} · 访谈计划与提纲")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), len(cards), len(sessions)
