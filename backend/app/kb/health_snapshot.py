"""六期 B56：知识健康每日快照（docs/知识中心整体架构.md 12.1、12.4 第 2 条）。

- worker 每天（_daily）调 take() 存一份：按 health_dims.overview 的结果，每格只留三维值、颜色、最差维、格上分数、
  红色级别和必填缺的个数，另存规则版本、本体版本与每产品近期可写率；只存数值和编号，不存检查点清单、条目正文与客户信息。
- 一天一份（UTC 日期，snap_date 唯一）：同日重跑不覆盖，返回已有那份（可重复执行）；应急 python -m app.cli kb-health-snapshot。
- 查询：get() 按日期或快照编号；latest_id() 给立项预检卡记快照编号（B48 接入）；trend() 读快照出 N 天趋势。
只读知识区与项目元数据、不调模型、不写审计。
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..models.kb import KbHealthSnapshot

KEEP = ("status", "score", "worst", "dims", "red_level", "required_missing_count")
WRITABLE_KEEP = ("product", "basis", "recent_projects", "chapters", "writable", "rate")


def _compact(cells: dict[str, dict[str, dict[str, Any]]]) -> dict[str, dict[str, dict[str, Any]]]:
    return {prod: {dom: {k: c[k] for k in KEEP if k in c} for dom, c in doms.items()} for prod, doms in cells.items()}


def take(db: Session, day: date | None = None, data: dict[str, Any] | None = None,
         actor: str = "platform") -> tuple[KbHealthSnapshot, bool]:
    """存当天快照；已有则原样返回。返回（快照，是否新建）。data 缺省时现算 health_dims.overview。"""
    day = day or utcnow().date()
    old = db.scalar(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date == day))
    if old is not None:
        return old, False
    if data is None:
        from . import health_dims
        data = health_dims.overview(db)
    snap = KbHealthSnapshot(
        snap_date=day, rules_version=str(data["rules_version"]), ontology_version=str(data.get("ontology_version") or ""),
        recent_days=int(data.get("recent_days") or 0),
        domains=[{"key": d["key"], "name": d["name"]} for d in data.get("domains", [])],
        writable=[{k: w.get(k) for k in WRITABLE_KEEP} for w in data.get("writable", [])],
        cells=_compact(data.get("cells", {})), created_by=actor, created_at=utcnow())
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
            "writable": snap.writable, "cells": snap.cells, "errors": []}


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
        for prod, doms in s.cells.items():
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
