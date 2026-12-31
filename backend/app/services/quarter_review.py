"""六期 A175：季度评审一页（54-v4 X25，F2 指标看板延伸）。

给业务负责人：可写率走势对照签字前修改率、写稿用时、返工次数，三个季度并排，只看相关、不做归因。

- 评审的是“上一个已结束的季度”，并排它和此前两个季度；按季度现算，不建表（无迁移）。
- 可写率：季度内最后一份知识健康快照（B70 对账，app/kb/health_snapshot.py）各产品可写率的平均。
- 签字前修改率：季度内签署时记的各章签字前改动率（B73，app/kb/sign_calibration.py）平均，同一交付件重签只取最后一次。
- 写稿用时：证据齐到初稿齐的日历小时中位数（F2 draft_hours 同一口径，app/services/indicators.py）。
- 返工次数：季度内交付件提交后被退回的次数（sign_offs.action=return，已删项目不计）。
- 存档只记季度和四个数字进审计（不记评语原文，红线 4）；本季度存档后“我的任务”里的季度评审卡消失。
只出数字，不出项目代号、标题、正文；不调模型。
"""
from __future__ import annotations

import json
import statistics
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.clock import today as clock_today   # #2456 CI：季度按北京时间的“今天”切换
from ..models import AuditLog, Project, SignOff, User

ACTION = "indicators.quarter_review"
LINK = "/indicators#quarter"
METRICS = (("writable", "可写率", "%", "季度内最后一份知识健康快照各产品可写率的平均"),
           ("sign_edit", "签字前修改率", "%", "签署时各章 Agent 初稿到签署稿的改动行占比平均，重签取最后一次"),
           ("draft_hours", "写稿用时", " h", "证据齐到初稿齐的日历小时中位数（与指标看板“初稿时长”同口径）"),
           ("rework", "返工次数", "", "交付件提交后被退回的次数"))
NOTE = "可写率走势对照签字前修改率、写稿用时、返工次数；只看相关，不做归因"


def _qstart(d: date) -> date:
    return date(d.year, (d.month - 1) // 3 * 3 + 1, 1)


def _prev(q: date) -> date:
    return _qstart(q - timedelta(days=1))


def _next(q: date) -> date:
    return date(q.year + 1, 1, 1) if q.month == 10 else date(q.year, q.month + 3, 1)


def label(q: date) -> str:
    return f"{q.year} 年第 {(q.month - 1) // 3 + 1} 季度"


def reviewed(today: date) -> date:
    """要评审的季度（上一个已结束的季度）的首日。"""
    return _prev(_qstart(today))


def _dt(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _writable(db: Session, q: date, end: date) -> float | None:
    from ..kb import health_snapshot

    pts = health_snapshot.trend_v33(db, days=(end - q).days, end=end - timedelta(days=1))["points"]
    rates = [float(r["rate"]) for r in (pts[-1]["products"].values() if pts else []) if r.get("rate") is not None]
    return round(statistics.fmean(rates), 1) if rates else None


def sign_edit(db: Session, start: datetime, end: datetime) -> float | None:
    from ..kb.sign_calibration import ACTION as SIGN

    last: dict[str, dict] = {}
    for detail in db.scalars(select(AuditLog.detail).where(AuditLog.action == SIGN, AuditLog.result == "recorded",
                                                            AuditLog.at >= start, AuditLog.at < end).order_by(AuditLog.id)):
        try:
            x = json.loads(detail or "{}")
        except ValueError:
            continue
        last[str(x.get("ref", x.get("deliverable")))] = x
    rates = []
    for x in last.values():
        for v in (x.get("chapters") or {}).values():
            try:
                rates.append(float(v[1]))
            except (TypeError, ValueError, IndexError):
                continue
    return round(statistics.fmean(rates) * 100, 1) if rates else None


def _rework(db: Session, start: datetime, end: datetime) -> int:
    return int(db.scalar(select(func.count(SignOff.id)).join(Project, Project.id == SignOff.project_id).where(
        SignOff.action == "return", SignOff.created_at >= start, SignOff.created_at < end,
        Project.deleted_at.is_(None))) or 0)


def _quarter(db: Session, q: date) -> dict[str, Any]:
    from . import indicators

    end = _next(q)
    s, e = _dt(q), _dt(end)
    hours = indicators._draft_hours(db, s, e, None)
    return {"label": label(q), "start": str(q), "end": str(end),
            "writable": _writable(db, q, end), "sign_edit": sign_edit(db, s, e),
            "draft_hours": round(statistics.median(hours), 1) if hours else None, "rework": _rework(db, s, e)}


def archived(db: Session, q: date) -> bool:
    for d in db.scalars(select(AuditLog.detail).where(AuditLog.action == ACTION, AuditLog.result == "archived")):
        try:
            if json.loads(d or "{}").get("quarter") == str(q):
                return True
        except ValueError:
            continue
    return False


def summary(db: Session, today: date | None = None) -> dict[str, Any]:
    q = reviewed(today or clock_today())
    qs = [_prev(_prev(q)), _prev(q), q]
    return {"quarter": str(q), "label": label(q), "archived": archived(db, q), "note": NOTE,
            "metrics": [{"key": k, "name": n, "unit": u, "basis": b} for k, n, u, b in METRICS],
            "quarters": [_quarter(db, x) for x in qs]}


def archive(db: Session, user: User, today: date | None = None) -> dict[str, Any]:
    """存档本次评审的季度：只记季度和四个数字（不记评语原文）；重复存档不重复记。"""
    rep = summary(db, today)
    if not rep["archived"]:
        cur = rep["quarters"][-1]
        audit.record(db, actor=user.username, action=ACTION, result="archived", quarter=rep["quarter"],
                     **{k: cur[k] for k, *_ in METRICS})
    return {"quarter": rep["quarter"], "archived": True}


def due(today: date) -> date:
    """评审截止：季度第一个月月底。"""
    q = _qstart(today)
    return date(q.year, q.month + 1, 1) - timedelta(days=1)


def tasks(db: Session, today: date | None = None) -> list[dict[str, Any]]:
    """给业务负责人：上季度还没存档就出一张季度评审卡。"""
    today = today or clock_today()
    q = reviewed(today)
    if archived(db, q):
        return []
    return [{"kind": "quarter_review", "ref_id": q.year * 10 + (q.month - 1) // 3 + 1,
             "title": f"季度评审：{label(q)} 知识与交付效率一页", "link": LINK, "due": due(today)}]
