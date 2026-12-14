"""六期 B51：人改动回流学习月度汇总（docs/交付链人机分工与页面.md 第七节 9；docs/知识健康口径v3.3.md 第 11 项）。

不另起一套，全部复用已有：
- 痕迹收集：B46 静默萃取 `silent_mining.collect()`（卡片选择、“我来定”理由、人工定稿改动，及本项新增的母版推翻），
  范围同 F4（非严格保护、客户同意回流、近一个月、跨 ≥2 个项目成簇），只用计数和类别，不读正文；
- 签字前改动：B73 `sign_calibration.metrics()`（复用 revision_mining 的按行对比）；
- 候选：B46 `silent_mining.run_month()` 落萃取题派给知识专家（我的任务“候选做法待认可”），专家一键认可后经投料箱进
  B17 公司做法确认队列，由非作者知识专家拍板（只三类专家认可：公司做法 / 黄金样例 / 基准数据，12-04 决定）。
产出：每月一份汇总——哪类段落总被改（sections）、哪份母版总被推翻（masters）、哪类卡总不按推荐（cards）、
哪类卡常“我来定”（self_decided）。汇总数字进知识健康页（GET /api/kb/health/revision-monthly，只读、不含项目代号）。
调度：worker 每日检查，本月还没汇总且没有排着的任务就 jobs.enqueue() 一次；审计 b51.revision_monthly 只记计数与汇总哈希。
纯程序、不调模型。资质边界：只归纳知识改进候选，不涉及测评或认证结论。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Job
from ..services import jobs
from .demand_discovery import _details

ACTION = "b51.revision_monthly"
JOB_KIND = "b51.revision_monthly"
GROUPS = {"sections": "silent_edit", "masters": "silent_master", "cards": "silent_card", "self_decided": "silent_self"}
HISTORY_MONTHS = 6


def _month(now: datetime) -> str:
    return now.strftime("%Y-%m")


def summarize(db: Session, now: datetime | None = None) -> dict[str, Any]:
    """近一个月的汇总（只读）：各组按项目数、次数从多到少；B73 签字前改动的计数。"""
    from ..project import silent_mining
    from . import sign_calibration

    now = now or utcnow()
    signals = silent_mining.collect(db, now)
    out: dict[str, Any] = {}
    for group, signal in GROUPS.items():
        rows = [{"topic": s.topic, "projects": s.projects, "count": s.count} for s in signals if s.signal == signal]
        out[group] = sorted(rows, key=lambda r: (-r["projects"], -r["count"], r["topic"]))
    out["counts"] = {g: len(out[g]) for g in GROUPS}
    cal = sign_calibration.metrics(db, now - timedelta(days=silent_mining.MONTH_DAYS), now)
    out["calibration"] = {k: cal[k] for k in ("judged", "lenient", "strict", "rate")}
    return out


def _done_months(db: Session) -> set[str]:
    return {str(x.get("month")) for _, x in _details(db, (ACTION,), result="allowed")}


def run(db: Session, now: datetime | None = None, *, actor: str = "platform") -> dict[str, Any]:
    """一轮：本月已汇总则跳过；否则 B46 出候选（开关关时不出）→ 汇总 → 审计（只记计数与哈希）。"""
    from ..project import silent_mining

    now = now or utcnow()
    month = _month(now)
    if month in _done_months(db):
        return {"month": month, "status": "skipped"}
    candidates = silent_mining.run_month(db, now, actor=actor)
    summary = summarize(db, now)
    digest = hashlib.sha256(json.dumps(summary, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    audit.record(db, actor=actor, action=ACTION, result="allowed", month=month, counts=summary["counts"],
                 calibration=summary["calibration"], candidates=candidates, summary_sha256=digest)
    return {"month": month, "status": "done", "counts": summary["counts"], "candidates": candidates}


def enqueue_due(db: Session, now: datetime | None = None) -> int | None:
    """worker 每日调用：本月还没汇总、也没有排着的任务才排一个。"""
    if _month(now or utcnow()) in _done_months(db):
        return None
    pending = db.scalar(select(Job.id).where(Job.kind == JOB_KIND, Job.status.in_((jobs.QUEUED, jobs.RUNNING)))
                        .limit(1))
    if pending is not None:
        return None
    return jobs.enqueue(db, JOB_KIND, {}, created_by="platform", max_attempts=2)


def listing(db: Session) -> dict[str, Any]:
    """知识健康页：本月（近一个月）汇总 + 近几个月的计数。"""
    hist: dict[str, dict[str, Any]] = {}
    for _, x in _details(db, (ACTION,), result="allowed"):
        m = str(x.get("month"))
        hist[m] = {"month": m, "counts": x.get("counts") or {}, "calibration": x.get("calibration") or {},
                   "candidates": int((x.get("candidates") or {}).get("new", 0))}
    history = [hist[m] for m in sorted(hist, reverse=True)[:HISTORY_MONTHS]]
    return {"month": _month(utcnow()), "summary": summarize(db), "history": history}


@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext | None) -> None:  # noqa: ARG001
    from ..core.db import SessionLocal

    with SessionLocal() as db:
        run(db)
