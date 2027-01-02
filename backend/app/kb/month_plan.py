"""六期 B50：每月知识建设计划（docs/工作项编号.md B50；知识健康口径 v3.3：衡量部分并入 B73，本模块只做计划）。

- 生成：worker 每天调 ensure()：本月还没有计划（每月 1 日起）或缺口池 / 专家工时变了（月中刷新）就排一个 kb.month_plan 任务，
  已有没做完的不重复排；任务调 build()。
- 取数：缺口池未关闭的缺口（app/kb/gap_pool.py；暂无可用来源、等项目沉淀的不进计划）、B70 对账缺口（reconcile.gap_list：
  排序值、是否红格、按层预估工时）、gap_plan 已排的需要日期与涉及项目数（need_by、demand）。
- 排序：近期要用的必填缺（红格且有在办 / 近期项目要用，或需要日期在本月内）> 红格 > 橙格 > 其他缺口；同档按排序值从高到低，
  再按需要日期。知识管理员可把某条调到第 n 位（须写一句理由，审计只记长度），本月内重排时保留。
- 排期：知识专家人数 × 每周工时（TASKS_EXPERT_WEEK_MINUTES）按周装（本月剩余天数折算），按次序装得下的排进本月第几周，
  装不下的（及其后的）列“下月”，次序不打乱。月中重排时本月已完成的条目留在计划里。
- 存放：复用 B56 每日快照（kb_health_snapshots.cells 保留键 __b50__），只存缺口编号、档次、分钟、周次、规则版本与快照编号，
  不存缺口键和任何原文；不新建表、不加迁移。
- 给 B73：outcome() 只给完成情况数值（目标、完成、取消、未完成、下月、分档、按周累积、修订次数与快照编号），衡量逻辑不在这里。
个人事项照旧走“我的任务”（gap_plan 派的萃取题、征集卡与认可卡），这里不另建入口。只读库内计数、不调模型。
- 由谁（#1730，总成 6.2 / 走查 C10）：每行给 who / who_kind（human 人 / agent 平台在补 / review 审核中，口径同 gap_board.owner）；
  排进本月的萃取题、征集卡还没派人的，按 gap_plan 派人规则（做过同类项目的人 → 知识专家 → 知识管理员兜底）写 assignee，
  “我的任务”经 _src_kb_gap 出卡；已派的不改，同一缺口只一张卡；审计只记缺口编号、被派人与来源。
"""
from __future__ import annotations

import calendar
import hashlib
from collections import Counter
import json
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.db import utcnow
from ..core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT
from ..models import Job, KbGap, User, UserRole
from ..models.kb import KbHealthSnapshot
from ..services import jobs
from . import gap_board, gap_plan, gap_pool, health_snapshot
from ..core.errors import ServiceError

KEY = "__b50__"
JOB_KIND = "kb.month_plan"
RULES_VERSION = "b50-1"
TIERS = {0: "近期要用的必填缺", 1: "红格", 2: "橙格", 3: "其他缺口"}
HOURS = {"依据": 0.25, "方法": 0.5, "实践": 1.0, "样例": 1.0, "行业参考": 0.5}   # 对账缺口没给工时时按层兜底（同 health_rules_v1）
ROUTE_LAYER = {"collect": "依据", "draft": "方法", "extract": "实践", "solicit": "实践"}
REASONS = ("monthly", "refresh", "priority")
NEXT_SHOWN = 20


class MonthPlanError(ServiceError):
    pass


def today() -> date:
    return utcnow().date()


def _bounds(day: date) -> tuple[date, date]:
    return day.replace(day=1), day.replace(day=calendar.monthrange(day.year, day.month)[1])


def _week_of(day: date) -> int:
    return (day.day - 1) // 7 + 1


def week_caps(day: date, week_minutes: int) -> list[dict[str, int]]:
    """从 day 起到月底，每周（1～7 日为第 1 周……）可用分钟；不满一周的按天折算。"""
    last = _bounds(day)[1]
    out = []
    for w in range(_week_of(day), _week_of(last) + 1):
        start, end = max(day.day, 7 * (w - 1) + 1), min(last.day, 7 * w)
        out.append({"week": w, "cap": round(week_minutes * (end - start + 1) / 7)})
    return out


def rank(entries: list[dict[str, Any]], pins: dict[str, int] | None = None) -> list[dict[str, Any]]:
    """档次 → 排序值从高到低 → 需要日期 → 编号；再把知识管理员调过的放到指定位次。"""
    out = sorted(entries, key=lambda e: (e["tier"], -e["score"], e["need_by"] or "9999", e["gap"]))
    for gid, pos in sorted((pins or {}).items(), key=lambda p: p[1]):
        hit = next((e for e in out if str(e["gap"]) == str(gid)), None)
        if hit is not None:
            out.remove(hit)
            out.insert(max(0, int(pos) - 1), hit)
    return out


def schedule(ordered: list[dict[str, Any]], caps: list[dict[str, int]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """按次序装进各周；第一条装不下的起全部列下月（不跳着装，次序不打乱）。"""
    bounds, acc = [], 0
    for c in caps:
        acc += c["cap"]
        bounds.append((c["week"], acc))
    used, planned = 0, []
    for i, e in enumerate(ordered):
        if used + e["minutes"] > acc:
            return planned, [{k: v for k, v in x.items() if k != "week"} for x in ordered[i:]]
        used += e["minutes"]
        planned.append({**e, "week": next(w for w, b in bounds if b >= used)})
    return planned, []


def _experts(db: Session) -> int:
    return len(set(db.scalars(select(User.id).join(UserRole, UserRole.user_id == User.id).where(
        UserRole.role_code == KNOWLEDGE_EXPERT, User.is_active.is_(True))))) or 1


def _open_gaps(db: Session) -> list[KbGap]:
    return list(db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.route != "project",
                                               KbGap.plan != gap_pool.UNAVAILABLE).order_by(KbGap.id)))


def fingerprint(db: Session, experts: int | None = None, week_minutes: int | None = None) -> str:
    """缺口池（未关闭、可排的缺口编号）与专家工时的指纹：变了就重排。"""
    raw = json.dumps([[g.id for g in _open_gaps(db)], experts or _experts(db),
                      week_minutes or get_settings().tasks_expert_week_minutes])
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def current(db: Session, month: str) -> tuple[KbHealthSnapshot, dict[str, Any]] | None:
    """本月最近一版计划（存在当月某天的快照里）。"""
    first, last = _bounds(date.fromisoformat(month + "-01"))
    for snap in db.scalars(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date >= first,
                                                          KbHealthSnapshot.snap_date <= last)
                           .order_by(KbHealthSnapshot.snap_date.desc())):
        plan = (snap.cells or {}).get(KEY)
        if plan and plan.get("month") == month:
            return snap, plan
    return None


def due(db: Session, day: date, *, experts: int | None = None, week_minutes: int | None = None) -> str | None:
    """要不要（重）排：本月没有计划 → monthly；缺口池或专家工时变了 → refresh；否则 None。"""
    cur = current(db, day.strftime("%Y-%m"))
    if cur is None:
        return "monthly"
    return "refresh" if cur[1].get("fingerprint") != fingerprint(db, experts, week_minutes) else None


def ensure(db: Session, day: date | None = None) -> int | None:
    """worker 每天调：需要时排一个 kb.month_plan 任务（已有没做完的不重复排）。返回任务编号。"""
    day = day or today()
    reason = due(db, day)
    if reason is None:
        return None
    pending = db.scalar(select(Job.id).where(Job.kind == JOB_KIND, Job.status.in_((jobs.QUEUED, jobs.RUNNING))).limit(1))
    if pending is not None:
        return None
    return jobs.enqueue(db, JOB_KIND, {"today": day.isoformat(), "reason": reason}, created_by="platform", max_attempts=2)


def _status(g: KbGap | None) -> str:
    if g is None or (g.status == "closed" and g.close_reason in ("dropped", "duplicate")):
        return "dropped"
    return "done" if g.status == "closed" else "open"


def _entry(g: KbGap, rec: dict[str, Any] | None, month_end: date) -> dict[str, Any]:
    layer = rec["layer"] if rec else ROUTE_LAYER.get(g.route, "依据")
    hours = float(rec.get("hours") or HOURS[layer]) if rec else HOURS[layer]
    near = g.demand > 0 or bool(rec and rec.get("projects")) or (g.need_by is not None and g.need_by <= month_end)
    red = bool(rec and rec.get("red"))
    tier = (0 if near else 1) if red else 2 if rec else 3
    return {"gap": g.id, "tier": tier, "score": float(rec["sort"] if rec else g.score or 0.0),
            "minutes": max(1, round(hours * 60)), "need_by": g.need_by.isoformat() if g.need_by else None,
            "layer": layer, "domain": ((rec.get("domains") or [""])[0] if rec else "")}


def fallback(db: Session, load: Counter, skip: list[str] | None = None) -> str:
    """没有做过同类项目的人可派时：知识专家按在办最少，再没有派知识管理员；在办已达上限（MAX_OPEN）的不派，都没有返回空。"""
    for role in (KNOWLEDGE_EXPERT, KNOWLEDGE_ADMIN):
        names = sorted(u for u in set(db.scalars(select(User.username).join(UserRole, UserRole.user_id == User.id).where(
            UserRole.role_code == role, User.is_active.is_(True)))) - set(skip or ()) if load[u] < gap_plan.MAX_OPEN)
        if names:
            return min(names, key=lambda u: (load[u], u))
    return ""


def _staff(db: Session, items: list[dict[str, Any]], recd: dict[str, dict[str, Any]], actor: str) -> int:
    """排进本月、要人补（萃取题 / 征集卡）且还没派人的缺口派人；已派的不动。返回派出张数。"""
    ids = [e["gap"] for e in items if not e.get("carried")]
    gaps = [g for g in db.scalars(select(KbGap).where(KbGap.id.in_(ids), KbGap.status == "open",
                                                      KbGap.route.in_(gap_plan.ASSIGNED), KbGap.assignee == ""))
            ] if ids else []
    if not gaps:
        return 0
    now = utcnow()
    gap_plan._assign(db, gaps, {g.gap_key: set((recd.get(g.gap_key) or {}).get("products") or ())
                                or gap_plan._key_products(g.gap_key) for g in gaps}, now)
    db.flush()
    load = Counter(db.scalars(select(KbGap.assignee).where(KbGap.status == "open", KbGap.assignee != "")))
    for g in gaps:
        if not g.assignee and (who := fallback(db, load, g.passed or [])):
            g.assignee, g.routed_at, g.remind_stage = who, now, 0
            load[who] += 1
    db.commit()
    done = [g for g in gaps if g.assignee]
    for g in done:
        audit.record(db, actor=actor, action="kb.month_plan.assign", result="allowed", gap=g.id, assignee=g.assignee,
                     source="月计划")
    return len(done)


def _save(db: Session, snap: KbHealthSnapshot, plan: dict[str, Any]) -> None:
    snap.cells = {**(snap.cells or {}), KEY: plan}
    db.commit()


def build(db: Session, day: date, *, reason: str = "monthly", rec: list[dict[str, Any]] | None = None,
          v33: dict[str, Any] | None = None, experts: int | None = None, week_minutes: int | None = None,
          actor: str = "platform") -> dict[str, Any]:
    """生成（或月中重排）本月计划，存进当天的 B56 快照；返回计划（只有编号和数值）。"""
    month = day.strftime("%Y-%m")
    month_end = _bounds(day)[1]
    experts = experts or _experts(db)
    week_minutes = week_minutes or get_settings().tasks_expert_week_minutes
    if rec is None:
        from . import reconcile
        rec = reconcile.gap_list(db)[0]
    recd = {g["key"]: g for g in rec}
    prev = current(db, month)
    old = prev[1] if prev else {}
    pins = dict(old.get("pins") or {})
    gaps = {g.id: g for g in db.scalars(select(KbGap).where(KbGap.id.in_([e["gap"] for e in old.get("items", [])])))}
    kept = [{**e, "carried": True} for e in old.get("items", []) if _status(gaps.get(e["gap"])) == "done"]
    kept_ids = {e["gap"] for e in kept}
    entries = [_entry(g, recd.get(g.gap_key), month_end) for g in _open_gaps(db) if g.id not in kept_ids]
    planned, nxt = schedule(rank(entries, pins), week_caps(day, experts * week_minutes))
    snap, _ = health_snapshot.take(db, day, actor=actor, v33=v33)
    revision = int(old.get("revision", 0)) + 1
    history = [*old.get("history", []), {"revision": revision, "snapshot_id": snap.id, "on": day.isoformat(),
                                         "reason": reason}]
    plan = {"month": month, "revision": revision, "rules_version": RULES_VERSION, "reconcile_rules": snap.rules_version,
            "snapshot_id": snap.id, "generated_on": day.isoformat(), "reason": reason, "experts": experts,
            "week_minutes": week_minutes, "capacity_minutes": sum(c["cap"] for c in week_caps(day, experts * week_minutes)),
            "fingerprint": fingerprint(db, experts, week_minutes), "pins": pins, "items": kept + planned, "next": nxt,
            "history": history}
    _save(db, snap, plan)
    staffed = _staff(db, planned, recd, actor)
    audit.record(db, actor=actor, action="kb.month_plan", result="allowed", month=month, revision=revision,
                 reason=reason, snapshot_id=snap.id, planned=len(planned), carried=len(kept), next=len(nxt),
                 assigned=staffed)
    return plan


def priority(db: Session, user: User, gap_id: int, pos: int, reason: str, day: date | None = None) -> dict[str, Any]:
    """知识管理员把某条缺口调到第 pos 位（须写理由；理由不存，审计只记长度），按原快照的数值重排。"""
    day = day or today()
    cur = current(db, day.strftime("%Y-%m"))
    if cur is None:
        raise MonthPlanError(404, "本月计划还没生成")
    if not reason.strip():
        raise MonthPlanError(422, "请写一句调整理由")
    snap, old = cur
    pool = [e for e in old["items"] if not e.get("carried")] + old.get("next", [])
    if all(e["gap"] != gap_id for e in pool):
        raise MonthPlanError(404, "本月计划里没有这条缺口")
    pins = {**old.get("pins", {}), str(gap_id): pos}
    entries = [{k: v for k, v in e.items() if k != "week"} for e in pool]
    planned, nxt = schedule(rank(entries, pins), week_caps(day, old["experts"] * old["week_minutes"]))
    revision = int(old["revision"]) + 1
    plan = {**old, "revision": revision, "pins": pins, "reason": "priority",
            "items": [e for e in old["items"] if e.get("carried")] + planned, "next": nxt,
            "history": [*old.get("history", []), {"revision": revision, "snapshot_id": snap.id,
                                                  "on": day.isoformat(), "reason": "priority"}]}
    _save(db, snap, plan)
    from . import reconcile
    _staff(db, planned, {g["key"]: g for g in reconcile.gap_list(db)[0]}, user.username)   # 与 build 同口径
    audit.record(db, actor=user.username, action="kb.month_plan.priority", result="allowed", month=plan["month"],
                 gap=gap_id, rank=pos, revision=revision, reason_len=len(reason))
    return {"revision": revision, "rank": pos}


def _weeks(items: list[dict[str, Any]], gaps: dict[int, KbGap], day: date, month: str) -> list[dict[str, Any]]:
    first, last = _bounds(date.fromisoformat(month + "-01"))
    live = [e for e in items if _status(gaps.get(e["gap"])) != "dropped"]
    done = [(gaps[e["gap"]].closed_at.date() if gaps[e["gap"]].closed_at else first)
            for e in live if _status(gaps.get(e["gap"])) == "done"]
    out = []
    for w in range(1, _week_of(last) + 1):
        end = min(last, first + timedelta(days=7 * w - 1))
        started = first + timedelta(days=7 * (w - 1)) <= day
        out.append({"week": w, "end": end.isoformat(), "planned": sum(e["week"] <= w for e in live),
                    "done": sum(d <= end for d in done) if started else None})
    return out


def _numbers(db: Session, plan: dict[str, Any], day: date) -> tuple[dict[str, Any], dict[int, KbGap]]:
    ids = [e["gap"] for e in plan["items"]] + [e["gap"] for e in plan.get("next", [])]
    gaps = {g.id: g for g in db.scalars(select(KbGap).where(KbGap.id.in_(ids)))} if ids else {}
    st = [_status(gaps.get(e["gap"])) for e in plan["items"]]
    target = sum(s != "dropped" for s in st)
    done = st.count("done")
    by_tier: dict[str, dict[str, int]] = {}
    for e, s in zip(plan["items"], st, strict=True):
        if s != "dropped":
            t = by_tier.setdefault(TIERS[e["tier"]], {"target": 0, "done": 0})
            t["target"] += 1
            t["done"] += s == "done"
    return {"month": plan["month"], "plan": True, "revision": plan["revision"], "rules_version": plan["rules_version"],
            "reconcile_rules": plan.get("reconcile_rules", ""), "snapshot_id": plan["snapshot_id"],
            "generated_on": plan["generated_on"], "target": target, "done": done, "dropped": st.count("dropped"),
            "open": st.count("open"), "progress": round(done * 100 / target) if target else 0,
            "next_count": len(plan.get("next", [])), "by_tier": by_tier,
            "capacity_minutes": plan["capacity_minutes"], "experts": plan["experts"],
            "planned_minutes": sum(e["minutes"] for e, s in zip(plan["items"], st, strict=True) if s == "open"),
            "weeks": _weeks(plan["items"], gaps, day, plan["month"])}, gaps


def progress(db: Session, day: date | None = None) -> int | None:
    """issue 2617：健康总览同心三环第三环“本月补齐进度”（%）；本月没有计划为 None。口径同 view()["progress"]。"""
    day = day or today()
    cur = current(db, day.strftime("%Y-%m"))
    return None if cur is None else _numbers(db, cur[1], day)[0]["progress"]


def _domain_names() -> dict[str, str]:
    """#2444：域键 → 本体里的域名称（月度计划按 域 · 层 汇总）；本体读不出时给空，页面退回原键。"""
    from . import ontology
    try:
        return {d.key: d.name for d in ontology.load().domains}
    except Exception:  # noqa: BLE001 — 本体文件缺或坏不影响计划页
        return {}


def view(db: Session, *, can_adjust: bool, day: date | None = None) -> dict[str, Any]:
    """知识健康页“本月计划”块：目标格数、完成进度、按周累积、条目（缺口键是编号，不含原文）。"""
    day = day or today()
    month = day.strftime("%Y-%m")
    cur = current(db, month)
    if cur is None:
        return {"month": month, "plan": False, "can_adjust": can_adjust}
    plan = cur[1]
    out, gaps = _numbers(db, plan, day)
    pins = plan.get("pins", {})
    domains = _domain_names()
    names = dict(db.execute(select(User.username, User.display_name).where(
        User.username.in_({g.assignee for g in gaps.values() if g.assignee}))).all()) if gaps else {}

    def who(g: KbGap | None) -> tuple[str, str]:
        if g is None or g.status != "open":
            return "", ""
        kind = "human" if g.route in gap_plan.ASSIGNED else gap_board.owner(g)
        if kind == "review":
            return "审核中", kind
        if kind == "agent":
            return "平台在补", kind
        if g.assignee:
            return names.get(g.assignee) or g.assignee, kind
        return (gap_board.WHO.get(g.plan, "知识管理员") if g.plan in gap_board.HUMAN_PLANS else "待派人"), kind

    def row(e: dict[str, Any]) -> dict[str, Any]:
        g = gaps.get(e["gap"])
        return {"gap_id": e["gap"], "key": g.gap_key if g else "", "tier": TIERS[e["tier"]], "layer": e.get("layer", ""),
                "domain": domains.get(e.get("domain", ""), e.get("domain", "")),
                "week": e.get("week"), "minutes": e["minutes"], "need_by": e.get("need_by"), "status": _status(g),
                "assigned": bool(g and g.assignee), "pinned": str(e["gap"]) in pins,
                **dict(zip(("who", "who_kind"), who(g), strict=True))}

    return {**out, "can_adjust": can_adjust, "items": [row(e) for e in plan["items"]],
            "next": [row(e) for e in plan.get("next", [])[:NEXT_SHOWN]]}


def outcome(db: Session, month: str) -> dict[str, Any]:
    """给 B73 的完成情况（只给数值与编号）：月末按当时状态算；衡量逻辑在 B73。"""
    cur = current(db, month)
    if cur is None:
        return {"month": month, "plan": False}
    plan = cur[1]
    last = _bounds(date.fromisoformat(month + "-01"))[1]
    out, _ = _numbers(db, plan, min(today(), last))
    return {**out, "revisions": plan["revision"],
            "snapshot_ids": sorted({h["snapshot_id"] for h in plan.get("history", [])}),
            "history": plan.get("history", [])}


@jobs.handler(JOB_KIND, with_db=True)
def _job(db: Session, payload: dict, ctx: jobs.JobContext | None) -> None:  # noqa: ARG001
    day = date.fromisoformat(payload["today"]) if payload.get("today") else today()
    reason = payload.get("reason") if payload.get("reason") in REASONS else "monthly"
    if due(db, day) is not None:         # 可重复执行：指纹没变就不再排
        build(db, day, reason=reason)
