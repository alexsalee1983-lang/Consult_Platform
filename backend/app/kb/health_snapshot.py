"""六期 B56：知识健康每日快照（docs/知识中心整体架构.md 12.1、12.4 第 2 条）。

- worker 每天（_daily）调 take() 存一份；一天一份（UTC 日期，snap_date 唯一）：同日重跑不覆盖，返回已有那份（可重复执行）；
  应急 python -m app.cli kb-health-snapshot。只存数值、编号与状态，不存条目正文与客户信息。
- 口径只有 B70 对账（reconcile.snapshot_data：每产品可写率、需求已定义率、依据层可用率与热力图三态格，规则版本 reconcile.version），
  存在 cells 的保留键 __v33__；writable 列另存每产品近期可写率。v3.3 第 4 波起旧三维健康度（health_dims）已下线，
  不再存旧格子；早先快照里的旧格子留着不读。
- 本体版本（B76）：take() 记当时的本体版本（expert_signoff.ontology_version，12 统一域复核关闭时自动 +1）；
  趋势里相邻两点本体版本不同（前一点非空）标 ontology_changed，页面与规则变更一样画口径变更标记。
- 查询：get() 按日期或快照编号；latest_id() 给立项预检卡记快照编号（B48 接入）；trend_v33() 出趋势，规则版本变化处标口径变更。
只读知识区与项目元数据、不调模型、不写审计。不新建表、不加迁移。
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..models.kb import KbHealthSnapshot

V33 = "__v33__"


def take(db: Session, day: date | None = None, *, actor: str = "platform",
         v33: dict[str, Any] | None = None, ontology: str | None = None,
         refresh: bool = False) -> tuple[KbHealthSnapshot, bool]:
    """存当天快照；已有则原样返回。返回（快照，是否新建）。v33 缺省时现算 reconcile.snapshot_data（B70 唯一口径）。
    refresh=True（六期 B59 依据换版 / 废止当天降级后）：已有当天快照时按现状重算覆盖。"""
    day = day or utcnow().date()
    old = db.scalar(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date == day))
    if old is not None and not refresh:
        return old, False
    if v33 is None:
        from . import reconcile
        v33 = reconcile.snapshot_data(db)
    if ontology is None:
        from .expert_signoff import ontology_version
        ontology = ontology_version(db)
    prods = v33.get("products") or {}
    if old is not None:
        old.rules_version, old.recent_days = str(v33.get("rules_version") or ""), int(v33.get("recent_days") or 0)
        old.writable = [{"product": p, "basis": r.get("basis"), "rate": r.get("rate")} for p, r in sorted(prods.items())]
        old.cells, old.created_by, old.created_at = {V33: v33}, actor, utcnow()
        old.ontology_version = ontology[:32]
        db.commit()
        return old, False
    snap = KbHealthSnapshot(
        snap_date=day, rules_version=str(v33.get("rules_version") or ""), ontology_version=ontology[:32],
        recent_days=int(v33.get("recent_days") or 0), domains=[],
        writable=[{"product": p, "basis": r.get("basis"), "rate": r.get("rate")} for p, r in sorted(prods.items())],
        cells={V33: v33}, created_by=actor, created_at=utcnow())
    db.add(snap)
    try:
        db.commit()
    except IntegrityError:          # 两个 worker 同时排：以先写成的为准
        db.rollback()
        return db.scalars(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date == day)).one(), False
    return snap, True


def get(db: Session, *, day: date | None = None, snap_id: int | None = None) -> KbHealthSnapshot | None:
    if snap_id is not None:
        return db.get(KbHealthSnapshot, snap_id)
    return db.scalar(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date == day))


def latest_id(db: Session) -> int | None:
    """最近一份快照编号（立项预检卡引用）。"""
    return db.scalar(select(KbHealthSnapshot.id).order_by(KbHealthSnapshot.snap_date.desc()).limit(1))


def trend_v33(db: Session, days: int = 90, end: date | None = None, product: str | None = None) -> dict[str, Any]:
    """B70 新口径趋势：每点每产品可写率、需求已定义率与依据层可用率；规则版本与前一点不同处 rules_changed=True（口径变更标记）。
    预计达标：点不足 4 周只给“趋势向好 / 放缓”，够了按首末斜率给到达 target 的旬区间，不给单日。"""
    end = end or utcnow().date()
    rows = db.scalars(select(KbHealthSnapshot).where(
        KbHealthSnapshot.snap_date > end - timedelta(days=days), KbHealthSnapshot.snap_date <= end)
        .order_by(KbHealthSnapshot.snap_date)).all()
    points: list[dict[str, Any]] = []
    for s in rows:
        v = (s.cells or {}).get(V33)
        if not v:
            continue
        prods = {p: r for p, r in (v.get("products") or {}).items() if not product or p == product.upper()}
        prev = points[-1]["rules_version"] if points else None
        prev_o = points[-1]["ontology_version"] if points else ""
        onto = s.ontology_version or ""
        points.append({"date": str(s.snap_date), "rules_version": v.get("rules_version", ""),
                       "rules_changed": prev is not None and prev != v.get("rules_version", ""),
                       "ontology_version": onto, "ontology_changed": bool(prev_o and onto and prev_o != onto),
                       "products": {p: {k: r.get(k) for k in ("rate", "defined_rate", "basis_rate")}
                                    for p, r in prods.items()}})
    return {"days": days, "end": str(end), "points": points, "outlook": outlook(points)}


TARGET_RATE = 90


def _xun(d: date) -> str:
    return f"{d.month} 月{'上' if d.day <= 10 else '中' if d.day <= 20 else '下'}旬"


def outlook(points: list[dict[str, Any]], target: int = TARGET_RATE) -> dict[str, dict[str, str]]:
    """每产品：数据不足 28 天只写 趋势向好 / 放缓；够了给预计达标的旬区间（斜率 ±25%）。"""
    out: dict[str, dict[str, str]] = {}
    prods = {p for pt in points for p in pt["products"]}
    for p in sorted(prods):
        ser = [(date.fromisoformat(pt["date"]), pt["products"][p]["rate"]) for pt in points
               if p in pt["products"] and pt["products"][p].get("rate") is not None]
        if len(ser) < 2:
            out[p] = {"trend": "数据不足"}
            continue
        (d0, r0), (d1, r1) = ser[0], ser[-1]
        span = (d1 - d0).days
        trend = "趋势向好" if r1 > r0 else "放缓"
        if r1 >= target:
            out[p] = {"trend": "已达标"}
        elif span < 28 or r1 <= r0:
            out[p] = {"trend": trend}
        else:
            days_left = (target - r1) / ((r1 - r0) / span)
            lo, hi = d1 + timedelta(days=round(days_left * 0.75)), d1 + timedelta(days=round(days_left * 1.25))
            out[p] = {"trend": trend, "eta": _xun(lo) if _xun(lo) == _xun(hi) else f"{_xun(lo)}～{_xun(hi)}"}
    return out
