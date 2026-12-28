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
  recent_reports()：最近 N 份日报（#2350：python -m app.cli kb-flow --daily N --json，结果单由 scripts/result_close.py 判连续达标）。
  beat_plan()：周计划按存量触发——在途直接采集缺口不足 gap_pool.DEFAULT_CAP、还有待排缺口、没有在跑的计划任务时
    立刻排 kb.gap_week（原来只每周一次）；每周一次的兜底照旧。候选晋级与补排抽检每小时一轮见 candidate（#2248）。
#2345：停滞时 hints() 按部署配置给出可能原因（近 24 小时没出下发包 → 部署机 kb_acquire_sync.sh 定时任务；
  KB_INGEST_DIR 没配；KB_BATCH_DIR 下读不到清单 → KB_DOWNLOADS_DIR 挂载），写进报警卡、审计与错误日志。
#2349（12-29 诊断第 5 条，负责人“同意！”）：补全 / 抽检重排覆盖旧行会刷新 kb_reviews.created_at，初审、抽检流出与
  探针 handled15m 重扫即虚高、掩盖停滞。加第六环节“终态”terminal：近窗口内 发布（published_at）+ 驳回（状态 rejected 且
  窗口内有驳回记录）+ 重提（版本号 >1 的版本窗口内提交）；终态零流出即停滞，重扫刷不动。日报与探针改报 published_24h、
  rejected_24h、resubmitted_24h 与各车道存量（在审、候选、抽检待判）。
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

STAGES = ("collect", "ingest", "review", "sample", "publish", "terminal")
LABELS = {"collect": "采集", "ingest": "入库", "review": "初审", "sample": "抽检", "publish": "发布", "terminal": "终态"}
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


def terminal(db: Session, since: datetime, now: datetime) -> dict[str, int]:
    """#2349 终态流量：发布 + 驳回 + 重提（只看版本自身时间与驳回记录，补全 / 抽检重扫刷新 created_at 不计入）。"""
    rejects = select(KbReview.version_id).where(KbReview.decision == "reject", KbReview.created_at >= since,
                                                KbReview.created_at < now)
    got = {"published": _count(db, KbVersion.published_at >= since, KbVersion.published_at < now),
           "rejected": _count(db, KbVersion.status == "rejected", KbVersion.id.in_(rejects)),
           "resubmitted": _count(db, KbVersion.version > 1, KbVersion.submitted_at >= since, KbVersion.submitted_at < now)}
    return {**got, "total": sum(got.values())}


def _manual_samples(db: Session) -> int:
    """候选里抽检待判、要等知识专家人工抽检的（开关关、校准退回、方法 / 实践层、Agent 拿不准）。"""
    from . import agent_sample

    on = agent_sample.enabled(db)[0]
    pending = db.scalars(select(KbVersion).where(KbVersion.status == "candidate", KbVersion.sample_state == "pending"))
    return sum(1 for v in pending if not (on and agent_sample.eligible(v)))


def _calib_samples(db: Session) -> int:
    """#2331 / #2332 方案 B：校准抽中、待知识专家事后复核的（等人工，单列便于日报看出；仍 pending 的已计入 manual）。"""
    from . import agent_sample

    return len(agent_sample.calib_due_ids(db))


def flows(db: Session, hours: int = 24, now: datetime | None = None) -> dict[str, dict[str, int]]:
    """近 hours 小时五环节的流入、流出与当前存量（条数）。"""
    now = now or utcnow()
    since = now - timedelta(hours=hours)

    def win(col: Any) -> tuple[Any, Any]:
        return col >= since, col < now

    returned = _urls(db, *win(KbDispatchPack.returned_at))
    created = _count(db, *win(KbVersion.created_at))
    cand = KbVersion.status == "candidate"
    term = terminal(db, since, now)
    in_review = _count(db, KbVersion.status == "in_review")
    open_cand = _count(db, cand, KbVersion.candidate_result == "")
    return {
        "collect": {"in": _urls(db, *win(KbDispatchPack.created_at)), "out": returned,
                    "stock": _urls(db, KbDispatchPack.status.in_(("dispatched", "collecting")))},
        "ingest": {"in": returned, "out": created, "stock": _urls(db, KbDispatchPack.status == "returned")},
        "review": {"in": created, "out": _reviewed(db, REVIEW_ROLES, since, now),
                   "stock": in_review},
        "sample": {"in": _count(db, *win(KbVersion.candidate_since), KbVersion.sample_state != ""),
                   "out": _reviewed(db, SAMPLE_ROLES, since, now),
                   "stock": _count(db, cand, KbVersion.sample_state == "pending"), "manual": _manual_samples(db), "calib": _calib_samples(db)},
        "publish": {"in": _count(db, *win(KbVersion.candidate_since)), "out": _count(db, *win(KbVersion.published_at)),
                    "stock": open_cand},
        "terminal": {"in": _count(db, *win(KbVersion.submitted_at)), "out": term["total"], "stock": in_review + open_cand,
                     "published": term["published"], "rejected": term["rejected"], "resubmitted": term["resubmitted"]},
    }


def stalled(fl: dict[str, dict[str, int]]) -> list[str]:
    """口径（负责人 12-27）：任一环节在窗口内零流出即停滞（终态 terminal 零发布零驳回零重提即停滞，#2349）；抽检存量全是等人工的不算（#2308 负责人 12-28）。"""
    return [s for s in STAGES if not fl[s]["out"] and not _waiting_manual(s, fl[s])]


def _waiting_manual(stage: str, f: dict[str, int]) -> bool:
    return stage == "sample" and f["stock"] > 0 and f.get("manual", 0) >= f["stock"]


def _has_manifest(root: str) -> bool:
    from pathlib import Path

    p = Path(root) if root else None
    return bool(p and p.is_dir() and next(p.rglob("*.csv"), None) is not None)


def hints(db: Session, bad: list[str], now: datetime | None = None) -> list[str]:
    """#2345：停滞环节可能的配置原因（只看配置与下发包条数，不读正文）；没停滞返回空表。"""
    from ..core.config import get_settings

    if not bad:
        return []
    now, s, out = now or utcnow(), get_settings(), []
    if "collect" in bad and db.scalar(select(KbDispatchPack.id).where(
            KbDispatchPack.created_at >= now - timedelta(hours=24), KbDispatchPack.created_at < now).limit(1)) is None:
        out.append("近 24 小时没出下发包：查部署机 scripts/kb_acquire_sync.sh 定时任务（cron）是否在跑、COMPOSE_DIR 是否指向本环境")
    if "ingest" in bad and not s.kb_ingest_dir:
        out.append("KB_INGEST_DIR 没配：采集回传批次不会自动入库")
    if not _has_manifest(s.kb_batch_dir):
        out.append(f"KB_BATCH_DIR（{s.kb_batch_dir or '未配'}）下读不到下载清单：SRC 积压回扫找不到原件，"
                   "查 KB_DOWNLOADS_DIR 挂载、资料仓是否拉到部署机")
    return out


def watch(db: Session, now: datetime | None = None, actor: str = "platform") -> dict[str, Any]:
    """近 STALL_HOURS 小时零流出的环节 → 报警卡 + 审计 + 错误日志 + 指标；没有停滞即关卡。"""
    now = now or utcnow()
    fl = flows(db, STALL_HOURS, now=now)
    bad = stalled(fl)
    for s in STAGES:
        metrics.KB_FLOW_STALLED.labels(stage=s).set(1 if s in bad else 0)
    card = db.scalar(select(KbAlarm).where(KbAlarm.status == "open", KbAlarm.kind == ALARM_KIND).limit(1))
    names = [LABELS[s] for s in bad]
    tips = hints(db, bad, now=now)
    counts = {"stages": names, "hours": STALL_HOURS, **{s: fl[s] for s in bad}, **({"hints": tips} if tips else {})}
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
                     out={s: fl[s]["out"] for s in STAGES}, stock={s: fl[s]["stock"] for s in STAGES}, hints=tips)
    if bad:
        log.error("知识流水线停滞：%s 近 %d 小时零流出%s", "、".join(names), STALL_HOURS,
                  "；可能原因：" + "；".join(tips) if tips else "")
    return {"stalled": bad, "flows": fl, "hints": tips}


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
    term = terminal(db, now - timedelta(hours=24), now)
    out = {"day": day, "flows": fl, "terminal_24h": term, "stalled_6h": stalled(flows(db, STALL_HOURS, now=now))}
    audit.record(db, actor=actor, action=DAILY_ACTION, result="allowed", **out)
    log.info("知识流水线日报 %s：published_24h=%d rejected_24h=%d resubmitted_24h=%d；%s；抽检等人工 %d（其中校准待复核 %d）",
             day, term["published"], term["rejected"], term["resubmitted"],
             "；".join(f"{LABELS[s]} 入 {fl[s]['in']} 出 {fl[s]['out']} 存 {fl[s]['stock']}" for s in STAGES),
             fl["sample"].get("manual", 0), fl["sample"].get("calib", 0))
    return out


def recent_reports(db: Session, n: int) -> list[dict[str, Any]]:
    """最近 n 份日报（按北京日期新到旧，每天取最后一份），只含 day / flows / stalled_6h 条数字段。"""
    out: dict[str, dict[str, Any]] = {}
    for detail in db.scalars(select(AuditLog.detail).where(AuditLog.action == DAILY_ACTION).order_by(AuditLog.id.desc())):
        d = json.loads(detail or "{}")                     # detail 只经 audit.record 写入，总是 JSON
        day = str(d.get("day") or "")
        if day and day not in out:
            out[day] = {"day": day, "flows": d.get("flows") or {}, "stalled_6h": d.get("stalled_6h") or []}
        if len(out) >= n:
            break
    return sorted(out.values(), key=lambda r: r["day"], reverse=True)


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
