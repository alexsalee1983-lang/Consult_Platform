"""六期 F.11 续（#1844，总成 F.11 第 2、3 条）：v3.5 成功指标块与“速度”块的服务端聚合。

只按产品（项目的服务产品）聚合，另给参与的项目数；不出项目代号、不出人（不做个人排名）；不读任何正文（红线 4）。
练习项目、已删项目不计。

成功指标（v3.5 默认目标）：
- wrap_seconds 收尾用时中位 ≤60 秒：审计 research.wrap 的 elapsed_ms（前端从打开收尾一屏到点“完成收尾”）；
- daily_confirm_minutes 每日收工确认用时中位 ≤15 分钟：同一项目、同一确认人、同一天（北京时间）首条到末条确认要点的间隔；
- anchor_adoption 挂点采纳率 ≥80%：本窗收尾场次里仍是 Agent 挂点的速记 ÷（其数 + judgment_events kind=anchor 里 Agent 挂点被改成别处的条数）；
- point_kept 要点“认”且未改占比 ≥70%：judgment_events kind=point 中 confirm ÷（confirm + edit + delete）；
- fact_traceable 事实清单可追溯（程序断言 100%）：本窗确认的要点里，能追到速记（source_items）或资料（lead_names）的占比。
后两项判断数据受 JUDGMENT_CAPTURE 管（默认关），关时值为空、注“未开启采集”。

速度块补：Agent 建议采纳率（采纳 / 改后采纳 / 不采纳，按判断类别）与返工（同一对象 7 天内再改或被退回的次数）。
每页主动作用时与慢交互次数在 app/core/metrics.speed_summary（前端上报，按路由模板）。
"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (AuditLog, DeliverableSection, Deliverable, JudgmentEvent, Meeting, MeetingItem, Project,
                      ResearchPoint, SectionVersion, SignOff)
from ..project import judgment, practice

OFF = "未开启采集"
BJ = timezone(timedelta(hours=8))
REWORK_DAYS = 7
# (key, 名称, 目标, 单位, 方向 le 越小越好 / ge 越大越好, 是否受 JUDGMENT_CAPTURE 管)
SPEC = (("wrap_seconds", "收尾用时中位", 60, "秒", "le", False),
        ("daily_confirm_minutes", "每日收工确认用时中位", 15, "分钟", "le", False),
        ("anchor_adoption", "挂点采纳率", 0.8, "比例", "ge", True),
        ("point_kept", "要点“认”且未改占比", 0.7, "比例", "ge", True),
        ("fact_traceable", "事实清单可追溯", 1.0, "比例", "ge", False))
ADOPT_LABEL = {"anchor": "挂点", "point": "要点", "card": "确认卡", "edit": "章节改稿"}


def _projects(db: Session) -> dict[int, Project]:
    return {p.id: p for p in db.scalars(select(Project).where(practice.real(), Project.deleted_at.is_(None)))}


def _median(xs: list[float]) -> float | None:
    return round(float(statistics.median(xs)), 1) if xs else None


def _ratio(pairs: list[tuple[int, int]]) -> float | None:
    n, d = sum(a for a, _ in pairs), sum(b for _, b in pairs)
    return round(n / d, 3) if d else None


def _group(samples: Iterable[tuple[Project, Any]], agg: Callable[[list], float | None]) -> tuple[float | None, list[dict], int]:
    by: dict[str, list] = defaultdict(list)
    pids: set[int] = set()
    allv: list = []
    for p, v in samples:
        by[p.service].append(v)
        pids.add(p.id)
        allv.append(v)
    rows = [{"product": k, "value": agg(v)} for k, v in sorted(by.items())]
    return agg(allv), rows, len(pids)


def _wrap(db: Session, ps: dict[int, Project], start: datetime, end: datetime) -> list[tuple[Project, float]]:
    by_code = {p.code: p for p in ps.values()}
    out = []
    for code, detail in db.execute(select(AuditLog.project_code, AuditLog.detail).where(
            AuditLog.action == "research.wrap", AuditLog.result == "ok", AuditLog.at >= start, AuditLog.at < end)):
        p = by_code.get(code)
        try:
            ms = json.loads(detail or "{}").get("elapsed_ms")
        except ValueError:
            continue
        if p is not None and isinstance(ms, (int, float)):
            out.append((p, ms / 1000))
    return out


def _confirm_spans(db: Session, ps: dict[int, Project], start: datetime, end: datetime) -> list[tuple[Project, float]]:
    days: dict[tuple, list[datetime]] = defaultdict(list)
    for pid, who, at in db.execute(select(ResearchPoint.project_id, ResearchPoint.confirmed_by,
                                          ResearchPoint.confirmed_at).where(
            ResearchPoint.confirmed_at >= start, ResearchPoint.confirmed_at < end,
            ResearchPoint.project_id.in_(list(ps)))):
        at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        days[(pid, who, at.astimezone(BJ).date())].append(at)
    return [(ps[k[0]], (max(v) - min(v)).total_seconds() / 60) for k, v in days.items()]


def _anchor_counts(db: Session, ps: dict[int, Project], start: datetime,
                   end: datetime) -> dict[int, tuple[int, int]]:
    """项目 → (Agent 挂点留着的速记数, Agent 挂点被改走的次数)。"""
    kept: dict[int, int] = defaultdict(int)
    for pid, _ in db.execute(select(Meeting.project_id, MeetingItem.id).join(Meeting, Meeting.id == MeetingItem.meeting_id)
                             .where(Meeting.wrapped_at >= start, Meeting.wrapped_at < end, MeetingItem.kind == "note",
                                    MeetingItem.checkpoint_by == "agent", Meeting.project_id.in_(list(ps)))):
        kept[pid] += 1
    moved: dict[int, int] = defaultdict(int)
    for e in _events(db, ps, start, end, "anchor"):
        a = e.attrs or {}
        if a.get("was_agent") and not a.get("same"):
            moved[e.project_id] += 1
    return {pid: (kept[pid], moved[pid]) for pid in set(kept) | set(moved)}


def _events(db: Session, ps: dict[int, Project], start: datetime, end: datetime, kind: str) -> list[JudgmentEvent]:
    return list(db.scalars(select(JudgmentEvent).where(JudgmentEvent.kind == kind, JudgmentEvent.created_at >= start,
                                                       JudgmentEvent.created_at < end,
                                                       JudgmentEvent.project_id.in_(list(ps)))))


def _point_counts(db: Session, ps: dict[int, Project], start: datetime, end: datetime) -> dict[int, tuple[int, int]]:
    acc: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for e in _events(db, ps, start, end, "point"):
        if e.category in ("confirm", "edit", "delete"):
            acc[e.project_id][1] += 1
            acc[e.project_id][0] += e.category == "confirm"
    return {k: (v[0], v[1]) for k, v in acc.items()}


def _traceable(db: Session, ps: dict[int, Project], start: datetime, end: datetime) -> dict[int, tuple[int, int]]:
    acc: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for pid, src, leads in db.execute(select(ResearchPoint.project_id, ResearchPoint.source_items,
                                             ResearchPoint.lead_names).where(
            ResearchPoint.status == "confirmed", ResearchPoint.confirmed_at >= start, ResearchPoint.confirmed_at < end,
            ResearchPoint.project_id.in_(list(ps)))):
        acc[pid][1] += 1
        acc[pid][0] += bool(src or leads)
    return {k: (v[0], v[1]) for k, v in acc.items()}


def summary(db: Session, start: datetime, end: datetime, ps: dict[int, Project] | None = None) -> dict[str, Any]:
    """v3.5 成功指标块：每项 value（全部）、by_product（按产品）、projects（参与项目数）、met（是否达标）。"""
    ps = _projects(db) if ps is None else ps
    capture = judgment.enabled()
    def adopt(db: Session, ps: dict[int, Project], start: datetime, end: datetime) -> dict[int, tuple[int, int]]:
        return {k: (a, a + b) for k, (a, b) in _anchor_counts(db, ps, start, end).items()}

    pairs = {"anchor_adoption": adopt, "point_kept": _point_counts, "fact_traceable": _traceable}
    out, pids = [], 0
    for key, name, target, unit, way, gated in SPEC:
        if gated and not capture:
            out.append({"key": key, "name": name, "target": target, "unit": unit, "direction": way, "value": None,
                        "by_product": [], "projects": 0, "met": None, "note": OFF})
            continue
        if key == "wrap_seconds":
            val, rows, n = _group(_wrap(db, ps, start, end), _median)
        elif key == "daily_confirm_minutes":
            val, rows, n = _group(_confirm_spans(db, ps, start, end), _median)
        else:
            val, rows, n = _group(((ps[pid], c) for pid, c in pairs[key](db, ps, start, end).items()), _ratio)
        met = None if val is None else (val <= target if way == "le" else val >= target)
        pids = max(pids, n)
        out.append({"key": key, "name": name, "target": target, "unit": unit, "direction": way, "value": val,
                    "by_product": rows, "projects": n, "met": met, "note": "" if val is not None else "窗内暂无数据"})
    return {"capture": capture, "metrics": out, "projects": pids}


def _adoption(db: Session, ps: dict[int, Project], start: datetime, end: datetime) -> dict[str, Any]:
    if not judgment.enabled():
        return {"capture": False, "note": OFF, "rows": []}
    cnt: dict[str, list[int]] = {k: [0, 0, 0] for k in ADOPT_LABEL}   # 采纳 / 改后采纳 / 不采纳
    for kept, moved in _anchor_counts(db, ps, start, end).values():
        cnt["anchor"][0] += kept
        cnt["anchor"][2] += moved
    for e in _events(db, ps, start, end, "point"):
        i = {"confirm": 0, "edit": 1, "delete": 2}.get(e.category)
        if i is not None:
            cnt["point"][i] += 1
    for e in _events(db, ps, start, end, "card"):
        a = e.attrs or {}
        if a.get("chose"):
            cnt["card"][0 if a.get("followed") else 2] += 1
    for e in _events(db, ps, start, end, "edit"):
        cnt["edit"][2 if e.category == "heavy" else 1] += 1
    rows = [{"kind": k, "label": ADOPT_LABEL[k], "adopted": a, "edited": b, "rejected": c,
             "rate": round((a + b) / (a + b + c), 3) if a + b + c else None} for k, (a, b, c) in cnt.items()]
    return {"capture": True, "note": "", "rows": rows}


def _rework(db: Session, ps: dict[int, Project], start: datetime, end: datetime) -> dict[str, Any]:
    """返工：章节在上一版 7 天内又出新版的次数（再改）；交付件提交后被退回的次数（重开）。"""
    last: dict[int, datetime] = {}
    again = 0
    q = (select(SectionVersion.section_id, SectionVersion.created_at)
         .join(DeliverableSection, DeliverableSection.id == SectionVersion.section_id)
         .join(Deliverable, Deliverable.id == DeliverableSection.deliverable_id)
         .where(Deliverable.project_id.in_(list(ps)), SectionVersion.created_at >= start - timedelta(days=REWORK_DAYS),
                SectionVersion.created_at < end)
         .order_by(SectionVersion.section_id, SectionVersion.created_at))
    for sid, at in db.execute(q):
        at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)   # SQLite 读回无时区
        prev = last.get(sid)
        if prev is not None and at >= start and at - prev <= timedelta(days=REWORK_DAYS):
            again += 1
        last[sid] = at
    returns = len(list(db.scalars(select(SignOff.id).where(SignOff.action == "return", SignOff.created_at >= start,
                                                           SignOff.created_at < end, SignOff.project_id.in_(list(ps))))))
    return {"days": REWORK_DAYS, "rows": [{"key": "sections", "label": "交付件章节 7 天内再改", "count": again},
                                          {"key": "returns", "label": "提交后被退回", "count": returns}]}


def speed(db: Session, start: datetime, end: datetime, ps: dict[int, Project] | None = None) -> dict[str, Any]:
    """速度块的服务端部分（采纳率与返工）；与 metrics.speed_summary 合并后出给看板。"""
    ps = _projects(db) if ps is None else ps
    return {"adoption": _adoption(db, ps, start, end), "rework": _rework(db, ps, start, end)}


def blocks(db: Session, start: datetime, end: datetime) -> tuple[dict[str, Any], dict[str, Any]]:
    """看板一次取齐（速度块服务端部分, 成功指标块），项目只查一次。"""
    ps = _projects(db)
    return speed(db, start, end, ps), summary(db, start, end, ps)
