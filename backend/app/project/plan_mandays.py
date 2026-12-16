"""issue 1229 ③④（迁移 0095）：交付管理 › 计划与人日、异常处理的关口拒签 / 迟签。

1. 人日：项目 × 人 × 周。估算只看平台内记录——本周在本项目交付件里写过章节的天数（每天记 1 天，最多 5 天），
   不装监控、不看电脑；以本人确认数为准，只能确认自己的。合同人日与变更登记册同口径（档位基准人日），
   预计完工 = 合同 + 已生效变更 + 待判定变更人日。Agent 不列行。
2. 调整计划 / 日程：项目经理保存，版本 +1（无记录即 v1）。影响客户会议的标“需客户确认”；
   结项推迟（end_shift_days）后超出合同工期的，自动登记一条“时间”类变更，待项目经理在登记册判定。
3. 客户侧安排：访谈日程按客户角色 × 周排开，单周 3 场以上标超负荷。
4. 关口拒签 / 迟签：D4、D5 签署后要客户确认；约定签回日期默认签署日 +3 天，项目经理可改；
   拒签须写原因并分流（内容 → 交付件批注、范围 → 自动登记变更、时间 → 调整计划）。迟签提醒平台只出文本，由人发出。
审计只记长度、天数、版本，不记原文。
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import allowed, audit
from . import bulk
from ..core.db import utcnow
from ..models import (
    ClientMeetingPlan,
    Deliverable,
    DeliverableSection,
    GateSignoff,
    Handover,
    InterviewSchedule,
    MandayEntry,
    PlanVersion,
    Project,
    ProjectMember,
    SectionVersion,
    User,
)
from ..services import guard
from ..core.errors import ServiceError

ACK_CODES = ("D4", "D5")
DEFAULT_SIGN_DAYS = 3
MAX_WEEK_DAYS, MAX_SUMMARY, MAX_REASON, MAX_SHIFT = 7.0, 200, 500, 365
OVERLOAD = 3
ROUTES = {"content": "内容问题 → 交付件批注", "scope": "范围问题 → 变更", "time": "时间问题 → 调整计划"}
NOT_MANAGER = "只有本项目项目经理能做"


class PlanError(ServiceError):
    pass


def _num(x: float) -> float | int:
    return int(x) if float(x).is_integer() else round(x, 1)


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _need_manager(db: Session, project: Project, user: User, action: str) -> None:
    if why := allowed.not_manager(db, project, user, NOT_MANAGER):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=project.code,
                     reason="not_manager")
        db.commit()
        raise PlanError(403, why)


def _guard(db: Session, user: User, project: Project, action: str, text: str) -> None:
    if text and guard.check(text).blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     reason="guard", length=len(text))
        db.commit()
        raise PlanError(422, "内容命中机密级检测，没有保存")


# ---- 人日 ----

def _active_days(db: Session, project: Project, week: date) -> dict[str, int]:
    """本周在本项目交付件里写过章节的天数（按作者）。"""
    start = datetime.combine(week, time.min, tzinfo=timezone.utc)
    secs = select(DeliverableSection.id).join(Deliverable, Deliverable.id == DeliverableSection.deliverable_id).where(
        Deliverable.project_id == project.id)
    rows = db.execute(select(SectionVersion.author, SectionVersion.created_at).where(
        SectionVersion.section_id.in_(secs), SectionVersion.created_at >= start,
        SectionVersion.created_at < start + timedelta(days=7))).all()
    days: dict[str, set[date]] = {}
    for who, at in rows:
        days.setdefault(who, set()).add(at.date())
    return {k: min(len(v), 5) for k, v in days.items()}


def logged_days(db: Session, project: Project, until: date) -> dict[date, float]:
    """issue 1348：工时日志——until（不含）之前每周的实际人日。平台内编辑记录估算（每人每天 1 天、每周最多 5 天），
    同一人同一周有本人确认数时以确认数为准。确认入口已下线，以后基本只剩估算。"""
    end = datetime.combine(until, time.min, tzinfo=timezone.utc)
    days: dict[tuple[str, date], set[date]] = {}
    rows = db.execute(select(SectionVersion.author, SectionVersion.created_at).join(
        DeliverableSection, DeliverableSection.id == SectionVersion.section_id).join(
        Deliverable, Deliverable.id == DeliverableSection.deliverable_id).where(
        Deliverable.project_id == project.id, SectionVersion.created_at < end)).all()
    for who, at in rows:
        days.setdefault((who, monday(at.date())), set()).add(at.date())
    per: dict[tuple[str, date], float] = {k: float(min(len(v), 5)) for k, v in days.items()}
    for r in db.scalars(select(MandayEntry).where(
            MandayEntry.project_id == project.id, MandayEntry.confirmed.is_not(None), MandayEntry.week < until)):
        per[(r.username, r.week)] = float(r.confirmed)
    weeks: dict[date, float] = {}
    for (_, w), d in per.items():
        weeks[w] = weeks.get(w, 0.0) + d
    return dict(sorted(weeks.items()))


def mandays(db: Session, project: Project, today: date | None = None) -> dict:
    from . import requirements
    today = today or date.today()
    week = monday(today)
    members = list(db.scalars(select(User.username).join(ProjectMember, ProjectMember.user_id == User.id).where(
        ProjectMember.project_id == project.id).order_by(User.username)))
    est = _active_days(db, project, week)
    saved = {r.username: r for r in db.scalars(select(MandayEntry).where(
        MandayEntry.project_id == project.id, MandayEntry.week == week))}
    rows = []
    for u in members:
        r = saved.get(u)
        e = est.get(u, 0)
        conf = r.confirmed if r else None
        rows.append({"username": u, "estimated": e,
                     "basis": f"平台内有编辑记录 {e} 天" if e else "本周平台内无编辑记录",
                     "confirmed": None if conf is None else _num(conf),
                     "status": "confirmed" if conf is not None else ("pending" if e else "none"),
                     "status_name": "本人已确认" if conf is not None else ("待本人确认" if e else "—")})
    series, cum = [], 0.0
    for w, d in logged_days(db, project, week + timedelta(days=7)).items():
        cum += d
        series.append({"week": w.isoformat(), "days": _num(d), "cum": _num(cum)})
    ch = requirements.summary(db, project, today)
    contract = float(ch["contract_days"])
    forecast = contract + float(ch["days_effective"]) + float(ch["days_pending"])
    over = forecast - contract
    text = (f"已用 {_num(cum)} 人日（合同 {_num(contract)}）；预计完工 {_num(forecast)} 人日"
            + (f"，超出的 {_num(over)} 人日来自变更登记册" if over > 0 else "，在合同内"))
    return {"week": week.isoformat(), "contract_days": _num(contract), "used_days": _num(cum),
            "forecast_days": _num(forecast), "series": series, "rows": rows, "conclusion": text,
            "note": "实际人日按平台内编辑记录逐周累计，不装监控；有本人确认数的周以确认数为准",
            "deviation": deviation(db, project, today)}


# ---- issue 1298（#1240 二c）：人日偏差提醒 ----

DEVIATION_LIMIT = 0.5


def _window(db: Session, project: Project, today: date) -> tuple[date, date] | None:
    """合同工期（开始, 预计结束）；缺开始或结束日期时 None。"""
    from . import pm_line
    pl = pm_line.plan(db, project, today)
    if not pl["start"]:
        return None
    start = date.fromisoformat(pl["start"])
    if pl["finish"]["planned"]:
        end = date.fromisoformat(pl["finish"]["planned"])
    elif project.total_weeks:
        end = start + timedelta(weeks=project.total_weeks)
    else:
        return None
    return (start, end) if end > start else None


def deviation(db: Session, project: Project, today: date | None = None, entries_required: bool = True) -> dict | None:
    """截至上周（本周一之前）的实际人日 − 计划人日（合同 + 已生效变更，按合同工期线性折算到本周一）。
    实际人日取工时日志（logged_days：编辑记录按周累计，本人确认数覆盖，issue 1348）。
    本周没过完不计；工时日志为空（entries_required）、缺工期或还没开工时 None，不打扰。"""
    from . import requirements
    today = today or date.today()
    cut = monday(today)
    log = logged_days(db, project, cut)
    actual = sum(log.values()) if log else None
    if actual is None and entries_required:
        return None
    win = _window(db, project, today)
    if win is None or cut <= win[0]:
        return None
    start, end = win
    ch = requirements.summary(db, project, today)
    total = float(ch["contract_days"]) + float(ch["days_effective"])
    planned = total * min((cut - start).days / (end - start).days, 1.0)
    dev = float(actual or 0) - planned
    over = abs(dev) > DEVIATION_LIMIT
    word = "超出" if dev > 0 else "少于"
    text = (f"截至 {cut.isoformat()}：实际 {_num(float(actual or 0))} 人日，计划 {_num(planned)} 人日"
            + (f"，{word}计划 {_num(abs(dev))} 天" if over else "，偏差在 0.5 天内"))
    return {"week": cut.isoformat(), "actual": _num(float(actual or 0)), "planned": round(planned, 2),
            "deviation": round(dev, 2), "over": over, "word": word, "text": text}


def deviation_projects(db: Session, project_ids: set[int], today: date | None = None) -> list[tuple[Project, dict]]:
    """我的任务用：项目经理名下偏差超过 0.5 天的项目。先一次查出工时日志非空的项目，其余不算（免 N+1）。"""
    if not project_ids:
        return []
    cut = monday(today or date.today())
    end = datetime.combine(cut, time.min, tzinfo=timezone.utc)
    ids = set(db.scalars(select(MandayEntry.project_id).where(
        MandayEntry.project_id.in_(project_ids), MandayEntry.confirmed.is_not(None),
        MandayEntry.week < cut).distinct()))
    ids |= set(db.scalars(select(Deliverable.project_id).join(
        DeliverableSection, DeliverableSection.deliverable_id == Deliverable.id).join(
        SectionVersion, SectionVersion.section_id == DeliverableSection.id).where(
        Deliverable.project_id.in_(project_ids), SectionVersion.created_at < end).distinct()))
    out = []
    for p in db.scalars(select(Project).where(Project.id.in_(ids), Project.deleted_at.is_(None)).order_by(Project.id)):
        if (d := deviation(db, p, today)) and d["over"]:
            out.append((p, d))
    return out


def confirm_manday(db: Session, user: User, project: Project, week: date, days: float) -> MandayEntry:
    if week.weekday() != 0:
        raise PlanError(422, "周须填周一的日期")
    if not 0 <= days <= MAX_WEEK_DAYS:
        raise PlanError(422, f"一周人日在 0～{MAX_WEEK_DAYS:g} 天")
    row = db.scalars(select(MandayEntry).where(MandayEntry.project_id == project.id,
                                               MandayEntry.username == user.username, MandayEntry.week == week)).first()
    if row is None:
        row = MandayEntry(project_id=project.id, username=user.username, week=week,
                          estimated=float(_active_days(db, project, week).get(user.username, 0)))
        db.add(row)
    row.confirmed, row.updated_at = float(days), utcnow()
    db.flush()
    audit.record(db, actor=user.username, action="plan.manday", result="allowed", project_code=project.code,
                 week=week.isoformat(), days=days)
    db.commit()
    return row


# ---- 调整计划 / 日程 ----

def _version_stats(db: Session, project: Project) -> tuple[int, int]:
    """(最新版本号, 结项累计推迟天数)；组合页等批量范围内一次查完所有项目，免 N+1。"""
    pre = bulk.rows(db, "plan_version_stats", project.id, lambda ids: bulk.group(db.execute(select(
        PlanVersion.project_id, func.max(PlanVersion.version), func.sum(PlanVersion.end_shift_days)).where(
        PlanVersion.project_id.in_(ids)).group_by(PlanVersion.project_id)).all(), lambda r: r[0]))
    if pre is not None:
        row = pre[0] if pre else None
    else:
        row = db.execute(select(PlanVersion.project_id, func.max(PlanVersion.version),
                                func.sum(PlanVersion.end_shift_days)).where(
            PlanVersion.project_id == project.id).group_by(PlanVersion.project_id)).first()
    return ((row[1] or 1), int(row[2] or 0)) if row else (1, 0)


def current_version(db: Session, project: Project) -> int:
    return _version_stats(db, project)[0]


def adjust_total(db: Session, project: Project) -> int:
    return _version_stats(db, project)[1]


def version_out(v: PlanVersion) -> dict:
    return {"version": v.version, "summary": v.summary, "shift_days": v.shift_days, "end_shift_days": v.end_shift_days,
            "client_meeting": v.client_meeting, "needs_client": v.client_meeting, "over_contract": v.over_contract,
            "change_order": {"id": v.change_order_id, "reg_code": f"BG-{v.change_order_id:02d}"}
            if v.change_order_id else None,
            "created_by": v.created_by, "created_at": v.created_at}


def versions(db: Session, project: Project) -> dict:
    rows = db.scalars(select(PlanVersion).where(PlanVersion.project_id == project.id).order_by(
        PlanVersion.version.desc())).all()
    return {"current": current_version(db, project), "adjust_days": adjust_total(db, project),
            "items": [version_out(v) for v in rows]}


def _contract_end(db: Session, project: Project) -> date | None:
    from . import pm_line
    pl = pm_line.plan(db, project)
    if pl["finish"]["planned"]:
        return date.fromisoformat(pl["finish"]["planned"])
    if pl["start"] and project.total_weeks:
        return date.fromisoformat(pl["start"]) + timedelta(weeks=project.total_weeks)
    return None


def adjust(db: Session, user: User, project: Project, summary: str, shift_days: int, end_shift_days: int,
           client_meeting: bool) -> PlanVersion:
    action = "plan.adjust"
    summary = (summary or "").strip()
    if not summary or len(summary) > MAX_SUMMARY:
        raise PlanError(422, f"调整说明必填，不超过 {MAX_SUMMARY} 字")
    if not (-MAX_SHIFT <= shift_days <= MAX_SHIFT and 0 <= end_shift_days <= MAX_SHIFT):
        raise PlanError(422, f"天数在 {MAX_SHIFT} 天以内，结项推迟不能为负")
    _need_manager(db, project, user, action)
    _guard(db, user, project, action, summary)
    total = adjust_total(db, project) + end_shift_days
    end = _contract_end(db, project)
    if end is None:
        over = end_shift_days > 0
    else:
        from . import pm_line
        pred = pm_line.plan(db, project)["finish"]["predicted"]
        over = end_shift_days > 0 and (date.fromisoformat(pred) if pred else end) + timedelta(days=total) > end
    ver = current_version(db, project) + 1
    co_id = None
    if over:
        from . import requirements
        weeks = min(-(-end_shift_days // 7), requirements.MAX_WEEKS)
        co = requirements.register(db, user, project, f"计划调整超合同工期：{summary}", "time",
                                   origin=f"调整计划 v{ver}", weeks=weeks,
                                   duration_days=min(end_shift_days, requirements.change_ledger.MAX_DURATION))
        co_id = co.id
    v = PlanVersion(project_id=project.id, version=ver, summary=summary, shift_days=shift_days,
                    end_shift_days=end_shift_days, client_meeting=client_meeting, over_contract=over,
                    change_order_id=co_id, created_by=user.username)
    db.add(v)
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 version=ver, shift_days=shift_days, end_shift_days=end_shift_days, client_meeting=client_meeting,
                 over_contract=over, change_order=co_id, length=len(summary))
    db.commit()
    db.refresh(v)
    return v


# ---- 客户侧安排 ----

def client_schedule(db: Session, project: Project) -> dict:
    row = db.scalars(select(InterviewSchedule).where(InterviewSchedule.project_id == project.id)).first()
    sessions = (row.sessions if row else []) or []
    grid: dict[str, dict[date, int]] = {}
    weeks: set[date] = set()
    for s in sessions:
        try:
            w = monday(date.fromisoformat(str(s.get("date", ""))))
        except ValueError:
            continue
        weeks.add(w)
        role = str(s.get("role") or "未填角色")
        grid.setdefault(role, {}).setdefault(w, 0)
        grid[role][w] += 1
    ws = sorted(weeks)
    rows = [{"role": r, "counts": [g.get(w, 0) for w in ws], "overload": any(g.get(w, 0) >= OVERLOAD for w in ws)}
            for r, g in sorted(grid.items())]
    return {"weeks": [w.isoformat() for w in ws], "rows": rows, "overload_at": OVERLOAD,
            "note": "按访谈日程排开；单周 3 场以上标超负荷，会前预读说明随邀约发出"}


# ---- 关口拒签 / 迟签 ----

def signoffs(db: Session, project: Project) -> dict[str, GateSignoff]:
    rows = bulk.rows(db, "gate_signoffs", project.id, lambda ids: bulk.group(db.scalars(select(GateSignoff).where(
        GateSignoff.project_id.in_(ids))), lambda r: r.project_id))
    if rows is None:
        rows = list(db.scalars(select(GateSignoff).where(GateSignoff.project_id == project.id)))
    return {r.deliverable_code: r for r in rows}


def due_for(d: Deliverable, row: GateSignoff | None) -> date | None:
    if row is not None and row.due:
        return row.due
    return d.updated_at.date() + timedelta(days=DEFAULT_SIGN_DAYS) if d.updated_at else None


def _ack_deliverable(project: Project, dcode: str) -> Deliverable:
    if dcode not in ACK_CODES:
        raise PlanError(422, "只有 " + "、".join(ACK_CODES) + " 签署后要客户确认")
    d = next((x for x in project.deliverables if x.code == dcode), None)
    if d is None:
        raise PlanError(404, "本项目没有这份交付件")
    return d


def set_signoff(db: Session, user: User, project: Project, dcode: str, due: date | None, refused: bool,
                route: str, reason: str) -> dict:
    d = _ack_deliverable(project, dcode)
    action = "plan.gate_refused" if refused else "plan.gate_due"
    reason = (reason or "").strip()
    if refused and (route not in ROUTES or not reason or len(reason) > MAX_REASON):
        raise PlanError(422, f"拒签须选分流（内容 / 范围 / 时间）并写原因，不超过 {MAX_REASON} 字")
    if not refused and due is None:
        raise PlanError(422, "填约定签回日期")
    _need_manager(db, project, user, action)
    _guard(db, user, project, action, reason)
    row = signoffs(db, project).get(dcode)
    if row is None:
        row = GateSignoff(project_id=project.id, deliverable_code=dcode)
        db.add(row)
    if due is not None:
        row.due = due
    if refused:
        row.refused, row.route, row.reason = True, route, reason
        if route == "scope" and not row.change_order_id:
            from . import requirements
            row.change_order_id = requirements.register(db, user, project, f"{dcode} 拒签（范围问题）：{reason}",
                                                        "scope", origin=f"{dcode} 拒签", affects=[dcode]).id
    row.updated_by, row.updated_at = user.username, utcnow()
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=dcode, due=row.due.isoformat() if row.due else None, route=row.route,
                 length=len(reason))
    db.commit()
    return signoff_out(d, row)


def signoff_out(d: Deliverable, row: GateSignoff | None) -> dict:
    due = due_for(d, row)
    return {"code": d.code, "title": d.title, "due": due.isoformat() if due else None,
            "refused": bool(row and row.refused), "route": row.route if row else "",
            "route_name": ROUTES.get(row.route, "") if row else "", "reason": row.reason if row else "",
            "change_order": {"id": row.change_order_id, "reg_code": f"BG-{row.change_order_id:02d}"}
            if row and row.change_order_id else None}


def reminder(db: Session, user: User, project: Project, dcode: str) -> dict:
    d = _ack_deliverable(project, dcode)
    row = signoffs(db, project).get(dcode)
    due = due_for(d, row)
    sent = d.updated_at.date().isoformat() if d.updated_at else "—"
    text = (f"您好：{d.title}（{dcode}）已于 {sent} 发出，约定 {due.isoformat() if due else '—'} 前签回，"
            f"烦请尽快确认；如有异议请直接写在批注里，我们会在下次会议前处理。—— {user.username}")
    return {"text": text, "note": "平台只生成文本，由你发出"}


def delete_for_project(db: Session, pid: int) -> int:
    from . import client_side
    n = client_side.delete_for_project(db, pid)    # issue 1372 客户侧安排、对外格式
    for m in (MandayEntry, PlanVersion, GateSignoff, ClientMeetingPlan, Handover):   # 1363 两表此前漏删，一并补上
        n += db.query(m).filter(m.project_id == pid).delete(synchronize_session=False)
    return n
