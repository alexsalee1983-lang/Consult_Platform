"""#2272 N5：知识流水线持续节拍与每日对账（负责人 2026-12-27“三条都同意”，Fable 诊断 N5）。

五环节（STAGES）各报 流入 / 流出 / 存量，只数条数，不读正文：
  采集 collect：下发包里的网址（流入：新登记的包；流出：已回传的包；存量：已下发、采集中的包）
  入库 ingest：回传的网址 → 新建知识版本（流入 = 采集流出；流出：新建版本；存量：已回传待核对的包）
  初审 review：新建版本 → 平台 / Agent 初审记录（agent、agent_fill、platform；去向状态记录不算）；存量：在审
  抽检 sample：进候选且要抽检的 → 抽检结论（sample_agent、sample）；存量：候选里抽检待判；
    manual：存量里等知识专家人工抽检的（不适用 Agent 抽检，#2308 负责人 12-28：单列“等人工”，不报停滞）；
    calib：其中校准抽中、Agent 结论待知识专家复核的（#2331，同属等人工）
  发布 publish：进候选 → 发布（published_at）；存量：候选里还没出结果
worker 每小时 tick()：
  watch()：任一环节近 STALL_HOURS（6）小时零流出 → 知识管理员报警卡 flow_stall（同类只一张，环节变化才更新）、
    审计 kb.flow_stall、错误日志、指标 cp_kb_flow_stalled{stage}；全部恢复流出即自动关卡（resolved_by=platform）。
  daily_report()：北京时间每天 REPORT_HOUR（9）点后第一轮记一份日报（审计 kb.flow_daily：近 24 小时五环节 + 当时停滞环节），
    同一北京日期只记一次；python -m app.cli kb-flow [--json] 随时现算。
  beat_plan()：周计划按存量触发——在途直接采集缺口不足 gap_pool.DEFAULT_CAP、还有待排缺口、没有在跑的计划任务时
    立刻排 kb.gap_week（原来只每周一次）；每周一次的兜底照旧。候选晋级与补排抽检每小时一轮见 candidate（#2248）。
不新建表、不加迁移；审计、日志只记条数与环节名。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import audit, metrics
from ..core.db import utcnow
from ..models import AuditLog, Job, KbAlarm, KbDispatchPack, KbGap, KbReview, KbVersion
from ..services import jobs
from . import gap_pool

log = logging.getLogger(__name__)

STAGES = ("collect", "ingest", "review", "sample", "publish")
LABELS = {"collect": "采集", "ingest": "入库", "review": "初审", "sample": "抽检", "publish": "发布"}
STALL_HOURS = 6
REPORT_HOUR = 9
BEIJING = timezone(timedelta(hours=8))
ALARM_KIND = "flow_stall"
STALL_ACTION = "kb.flow_stall"
DAILY_ACTION = "kb.flow_daily"
REVIEW_ROLES = ("agent", "agent_fill", "platform")
SAMPLE_ROLES = ("sample_agent", "sample")
WAITING = ("", "deferred", "waiting")      # 周计划还能排进直接采集的缺口


def _urls(db: Session, *cond: Any) -> int:
    return sum(len(u or []) for u in db.scalars(select(KbDispatchPack.urls).where(*cond)))


def _count(db: Session, *cond: Any) -> int:
    return int(db.scalar(select(func.count()).select_from(KbVersion).where(*cond)) or 0)


def _reviewed(db: Session, roles: tuple[str, ...], since: datetime, now: datetime) -> int:
    return int(db.scalar(select(func.count(func.distinct(KbReview.version_id)))
                         .where(KbReview.review_role.in_(roles), KbReview.created_at >= since,
                                KbReview.created_at < now)) or 0)


def _manual_samples(db: Session) -> int:
    """候选里抽检待判、要等知识专家人工抽检的（开关关、校准退回、方法 / 实践层、Agent 拿不准）。"""
    from . import agent_sample

    on = agent_sample.enabled(db)[0]
    pending = db.scalars(select(KbVersion).where(KbVersion.status == "candidate", KbVersion.sample_state == "pending"))
    return sum(1 for v in pending if not (on and agent_sample.eligible(v)))


def _calib_samples(db: Session) -> int:
    """#2331：候选里校准抽中、Agent 结论待知识专家复核的（已计入 manual，单列便于日报看出）。"""
    from . import agent_sample

    q = (select(KbReview.findings).join(KbVersion, KbVersion.id == KbReview.version_id)
         .where(KbVersion.status == "candidate", KbVersion.sample_state == "pending",
                KbReview.review_role == agent_sample.ROLE, KbReview.decision.in_(("approve", "reject"))))
    return sum(1 for f in db.scalars(q) if (f or {}).get("calibration"))


def flows(db: Session, hours: int = 24, now: datetime | None = None) -> dict[str, dict[str, int]]:
    """近 hours 小时五环节的流入、流出与当前存量（条数）。"""
    now = now or utcnow()
    since = now - timedelta(hours=hours)

    def win(col: Any) -> tuple[Any, Any]:
        return col >= since, col < now

    returned = _urls(db, *win(KbDispatchPack.returned_at))
    created = _count(db, *win(KbVersion.created_at))
    cand = KbVersion.status == "candidate"
    return {
        "collect": {"in": _urls(db, *win(KbDispatchPack.created_at)), "out": returned,
                    "stock": _urls(db, KbDispatchPack.status.in_(("dispatched", "collecting")))},
        "ingest": {"in": returned, "out": created, "stock": _urls(db, KbDispatchPack.status == "returned")},
        "review": {"in": created, "out": _reviewed(db, REVIEW_ROLES, since, now),
                   "stock": _count(db, KbVersion.status == "in_review")},
        "sample": {"in": _count(db, *win(KbVersion.candidate_since), KbVersion.sample_state != ""),
                   "out": _reviewed(db, SAMPLE_ROLES, since, now),
                   "stock": _count(db, cand, KbVersion.sample_state == "pending"), "manual": _manual_samples(db), "calib": _calib_samples(db)},
        "publish": {"in": _count(db, *win(KbVersion.candidate_since)), "out": _count(db, *win(KbVersion.published_at)),
                    "stock": _count(db, cand, KbVersion.candidate_result == "")},
    }


def stalled(fl: dict[str, dict[str, int]]) -> list[str]:
    """口径（负责人 12-27）：任一环节在窗口内零流出即停滞；抽检存量全是等人工的不算（#2308 负责人 12-28）。"""
    return [s for s in STAGES if not fl[s]["out"] and not _waiting_manual(s, fl[s])]


def _waiting_manual(stage: str, f: dict[str, int]) -> bool:
    return stage == "sample" and f["stock"] > 0 and f.get("manual", 0) >= f["stock"]


def watch(db: Session, now: datetime | None = None, actor: str = "platform") -> dict[str, Any]:
    """近 STALL_HOURS 小时零流出的环节 → 报警卡 + 审计 + 错误日志 + 指标；没有停滞即关卡。"""
    now = now or utcnow()
    fl = flows(db, STALL_HOURS, now=now)
    bad = stalled(fl)
    for s in STAGES:
        metrics.KB_FLOW_STALLED.labels(stage=s).set(1 if s in bad else 0)
    card = db.scalar(select(KbAlarm).where(KbAlarm.status == "open", KbAlarm.kind == ALARM_KIND).limit(1))
    names = [LABELS[s] for s in bad]
    counts = {"stages": names, "hours": STALL_HOURS, **{s: fl[s] for s in bad}}
    changed = False
    if bad and card is None:
        db.add(KbAlarm(kind=ALARM_KIND, status="open", count=1, batches=[], counts=counts, created_at=now, updated_at=now))
        changed = True
    elif bad and card is not None and (card.counts or {}).get("stages") != names:
        card.count, card.counts, card.updated_at = (card.count or 0) + 1, counts, now
        changed = True
    elif not bad and card is not None:
        card.status, card.resolved_by, card.resolved_at, card.updated_at = "resolved", actor, now, now
        changed = True
    db.commit()
    if changed:
        audit.record(db, actor=actor, action=STALL_ACTION, result="allowed", stalled=bad, hours=STALL_HOURS,
                     out={s: fl[s]["out"] for s in STAGES}, stock={s: fl[s]["stock"] for s in STAGES})
    if bad:
        log.error("知识流水线停滞：%s 近 %d 小时零流出", "、".join(names), STALL_HOURS)
    return {"stalled": bad, "flows": fl}


def _last_report_day(db: Session) -> str:
    detail = db.scalar(select(AuditLog.detail).where(AuditLog.action == DAILY_ACTION).order_by(AuditLog.id.desc()).limit(1))
    try:
        return str(json.loads(detail or "{}").get("day") or "")
    except ValueError:
        return ""


def daily_report(db: Session, now: datetime | None = None, actor: str = "platform") -> dict[str, Any] | None:
    """北京时间 REPORT_HOUR 点后、当天还没报过：记一份近 24 小时五环节日报（审计 kb.flow_daily），否则返回 None。"""
    now = now or utcnow()
    bj = now.astimezone(BEIJING)
    day = bj.date().isoformat()
    if bj.hour < REPORT_HOUR or _last_report_day(db) == day:
        return None
    fl = flows(db, 24, now=now)
    out = {"day": day, "flows": fl, "stalled_6h": stalled(flows(db, STALL_HOURS, now=now))}
    audit.record(db, actor=actor, action=DAILY_ACTION, result="allowed", **out)
    log.info("知识流水线日报 %s：%s；抽检等人工 %d（其中校准待复核 %d）", day,
             "；".join(f"{LABELS[s]} 入 {fl[s]['in']} 出 {fl[s]['out']} 存 {fl[s]['stock']}" for s in STAGES),
             fl["sample"].get("manual", 0), fl["sample"].get("calib", 0))
    return out


def plan_due(*, pending: bool, direct: int, waiting: int) -> bool:
    """周计划按存量触发：没有在跑的计划任务、在途直接采集不足一轮上限、还有待排缺口。"""
    return not pending and direct < gap_pool.DEFAULT_CAP and waiting > 0


def _plan_stock(db: Session) -> tuple[bool, int, int]:
    pending = db.scalar(select(Job.id).where(Job.kind == gap_pool.JOB_KIND,
                                             Job.status.in_((jobs.QUEUED, jobs.RUNNING))).limit(1)) is not None
    open_gap = KbGap.status == "open"
    direct = int(db.scalar(select(func.count()).select_from(KbGap).where(open_gap, KbGap.plan == "direct")) or 0)
    waiting = int(db.scalar(select(func.count()).select_from(KbGap).where(open_gap, KbGap.plan.in_(WAITING))) or 0)
    return pending, direct, waiting


def beat_plan(db: Session, actor: str = "platform") -> int | None:
    """存量够排就排一次 kb.gap_week，返回任务号；不到条件返回 None。"""
    pending, direct, waiting = _plan_stock(db)
    if not plan_due(pending=pending, direct=direct, waiting=waiting):
        return None
    return jobs.enqueue(db, gap_pool.JOB_KIND, {"beat": True}, created_by=actor, max_attempts=2)


def tick(db: Session) -> dict[str, Any]:
    """worker 每小时一轮：停滞告警、每日日报、周计划按存量触发。"""
    got = watch(db)
    report = daily_report(db)
    plan = beat_plan(db)
    return {"stalled": got["stalled"], "reported": report is not None, "plan_job": plan}
