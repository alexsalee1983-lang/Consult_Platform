"""六期 B56：知识健康每日快照（docs/知识中心整体架构.md 12.1、12.4 第 2 条）。

- worker 每天（_daily）调 take() 存一份：按 health_dims.overview 的结果，每格只留三维值、颜色、最差维、格上分数、
  红色级别和必填缺的个数，另存规则版本、本体版本与每产品近期可写率；只存数值和编号，不存检查点清单、条目正文与客户信息。
- 一天一份（UTC 日期，snap_date 唯一）：同日重跑不覆盖，返回已有那份（可重复执行）；应急 python -m app.cli kb-health-snapshot。
- 查询：get() 按日期或快照编号；latest_id() 给立项预检卡记快照编号（B48 接入）；trend() 读快照出 N 天趋势。
只读知识区与项目元数据、不调模型、不写审计。
六期 B70（知识健康口径 v3.3）：同一行另存对账结果，放在 cells 的保留键 __v33__（reconcile.snapshot_data：每产品可写率、
需求已定义率、依据层可用率与热力图三态格，规则版本 reconcile.version）；旧三维格子照存到 A64 改接、下线旧计算为止，
读旧格子的地方跳过以 __ 开头的键。trend_v33() 出新口径趋势，规则版本变化处标口径变更。不新建表、不加迁移。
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
KEEP = ("status", "score", "worst", "dims", "red_level", "required_missing_count")
WRITABLE_KEEP = ("product", "basis", "recent_projects", "chapters", "writable", "rate")


def _compact(cells: dict[str, dict[str, dict[str, Any]]]) -> dict[str, dict[str, dict[str, Any]]]:
    return {prod: {dom: {k: c[k] for k in KEEP if k in c} for dom, c in doms.items()}
            for prod, doms in cells.items() if not prod.startswith("__")}


def _old(cells: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in cells.items() if not k.startswith("__")}


def take(db: Session, day: date | None = None, data: dict[str, Any] | None = None,
         actor: str = "platform", v33: dict[str, Any] | None = None) -> tuple[KbHealthSnapshot, bool]:
    """存当天快照；已有则原样返回。返回（快照，是否新建）。data 缺省时现算 health_dims.overview，
    v33 缺省时现算 reconcile.snapshot_data（B70 新口径）。"""
    day = day or utcnow().date()
    old = db.scalar(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date == day))
    if old is not None:
        return old, False
    if data is None:
        from . import health_dims
        data = health_dims.overview(db)
    if v33 is None:
        from . import reconcile
        v33 = reconcile.snapshot_data(db)
    snap = KbHealthSnapshot(
        snap_date=day, rules_version=str(data["rules_version"]), ontology_version=str(data.get("ontology_version") or ""),
        recent_days=int(data.get("recent_days") or 0),
        domains=[{"key": d["key"], "name": d["name"]} for d in data.get("domains", [])],
        writable=[{k: w.get(k) for k in WRITABLE_KEEP} for w in data.get("writable", [])],
        cells={**_compact(data.get("cells", {})), V33: v33}, created_by=actor, created_at=utcnow())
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


def as_overview(snap: KbHealthSnapshot) -> dict[str, Any]:
    """快照按 health-dims 接口的形状返回（格子只含快照存的字段）。"""
    return {"snapshot_id": snap.id, "snapshot_date": str(snap.snap_date), "rules_version": snap.rules_version,
            "ontology_version": snap.ontology_version, "recent_days": snap.recent_days, "domains": snap.domains,
            "writable": snap.writable, "cells": _old(snap.cells), "errors": []}


def trend(db: Session, days: int = 30, end: date | None = None, product: str | None = None,
          domain: str | None = None) -> dict[str, Any]:
    """end（含）往前 days 天内的快照，按日期升序：每产品近期可写率、各色格数（red 另计 blocked）；
    给了 product 和 domain 时每点另带该格的 status、score、worst。没有快照的日子不出点。"""
    end = end or utcnow().date()
    rows = db.scalars(select(KbHealthSnapshot).where(
        KbHealthSnapshot.snap_date > end - timedelta(days=days), KbHealthSnapshot.snap_date <= end)
        .order_by(KbHealthSnapshot.snap_date)).all()
    points = []
    for s in rows:
        colors = {}
        for prod, doms in _old(s.cells).items():
            n = {"green": 0, "orange": 0, "red": 0, "blocked": 0}
            for c in doms.values():
                if c.get("status") in n:
                    n[c["status"]] += 1
                n["blocked"] += c.get("red_level") == "blocked"
            colors[prod] = n
        p: dict[str, Any] = {"snapshot_id": s.id, "date": str(s.snap_date), "rules_version": s.rules_version,
                             "writable": {w["product"]: w.get("rate") for w in s.writable}, "colors": colors}
        if product and domain:
            c = (s.cells.get(product) or {}).get(domain) or {}
            p["cell"] = {k: c.get(k) for k in ("status", "score", "worst")}
        points.append(p)
    return {"days": days, "end": str(end), "points": points}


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
        points.append({"date": str(s.snap_date), "rules_version": v.get("rules_version", ""),
                       "rules_changed": prev is not None and prev != v.get("rules_version", ""),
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
