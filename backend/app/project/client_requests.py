"""客户要求与安全事件通知台账（#1237 G2：兑现告知模板对客户的承诺）。

依据 docs/客户数据告知模板与合同条款.md：
- 附件一第八节、第 X.2 条第 4 款：客户书面要求（资料改仅现场使用、项目改严格保护、查看访问记录摘要、不参与经验积累）
  5 个工作日内落实 → 登记即算应落实时间 = 收到日期起第 5 个工作日（周一至周五，不扣法定节假日）当天结束（北京时间）。
  提前删除（10 个工作日）走 app/project/deletion.py 原有流程，不在这里重复登记。
- 附件二第七节、第 X.2 条第 6 款：发生或怀疑发生客户资料泄露、丢失、被未授权访问，发现后 24 小时内通知客户
  → kind=incident，应通知时间 = 发现时间 + 24 小时；落实时写通知方式与凭证编号（done_ref）。
- 第 X.2 条第 4 款：项目改严格保护（change_tier）——只能标准保护 → 严格保护；改档即时生效（全平台按 project.tier 判断），
  同时把“客户同意回流”关掉（严格保护不回流，红线 5），并自动落实未结的“改严格保护”要求。
  服务器上还留着的资料原件不自动删（删除须人工确认），改档结果里给出份数，由项目经理逐份标“仅现场使用”。
- 第 X.2 条第 2 款（#1237 第 7 条）：客户误交机密级资料“立即删除并告知客户”（misfiled）——删除证据时勾“客户误交”
  自动登记（register_misfiled，ref = 证据编号），也可手工登记（上传即被拦截、没进平台的）；应告知时间 = 登记 + 24 小时；
  ref 是本项目未删除的证据时不能落实（先删除再告知）。
- 第 X.2 条第 5 款、附件一第八节：访问记录摘要（access_summary）——按日期、账号、操作类别计数，只用审计日志的元数据，
  不含任何详情与客户原文；可导出 CSV 交给客户。

期限跟踪与超期升级（my_tasks.client_tasks）：未落实的要求给本项目项目经理出卡（安全事件恒为今天必须）；
超过期限仍未落实的，同时给业务负责人出“客户承诺超期”卡。

权限：登记、落实、改档、导出访问记录摘要只给本项目的项目经理；项目成员能看台账；非成员 404（接口层）。
审计只记编号、类别、日期和计数；文号、凭证不进审计（同删除申请）。
"""
from __future__ import annotations

import csv
import io
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.audit_names import name as action_name
from ..core.db import utcnow
from ..core.permissions import PROJECT_MANAGER, membership
from ..models import AuditLog, ClientRequest, Evidence, Project, ProjectDocument, User
from ..services import guard
from .deletion import add_working_days

BJ = timezone(timedelta(hours=8))
WORKING_DAYS = 5
INCIDENT_HOURS = 24
KINDS = {
    "local_only": "资料改为仅现场使用",
    "to_strict": "项目改为严格保护",
    "access_log": "查看访问记录摘要",
    "opt_out": "不参与经验积累",
    "incident": "安全事件通知客户",
    "misfiled": "误交资料删除并告知客户",
}
HOURS_24 = ("incident", "misfiled")          # 24 小时内通知 / 告知客户
OPEN, DONE = "open", "done"
REF_MAX = 64


class RequestError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def aware(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def due_of(kind: str, received_at: datetime) -> datetime:
    """应落实时间：安全事件、误交资料 = 发现 + 24 小时；其他 = 收到日期（北京时间）起第 5 个工作日当天结束。"""
    received_at = aware(received_at)
    if kind in HOURS_24:
        return received_at + timedelta(hours=INCIDENT_HOURS)
    day = add_working_days(received_at.astimezone(BJ).date(), WORKING_DAYS)
    return datetime.combine(day, time(23, 59, 59), tzinfo=BJ)


def _manager(db: Session, user: User, p: Project, action: str) -> None:
    m = membership(db, p.id, user.id)
    if m is None or m.project_role != PROJECT_MANAGER:
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code, reason="not_manager")
        db.commit()
        raise RequestError(403, "只有本项目的项目经理能操作")
    if p.deleted_at is not None:
        raise RequestError(409, "项目资料已删除")


def _clean_ref(db: Session, user: User, p: Project, action: str, ref: str, label: str) -> str:
    ref = (ref or "").strip()
    if not ref:
        raise RequestError(422, f"请填写{label}")
    if len(ref) > REF_MAX:
        raise RequestError(422, f"{label}不超过 {REF_MAX} 个字")
    result = guard.check(ref)
    if result.blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code,
                     reason="guard", categories=sorted({f.kind for f in result.findings}))
        db.commit()
        raise RequestError(422, f"{result.summary()}，没有保存")
    return ref


@dataclass
class View:
    r: ClientRequest
    now: datetime

    def out(self) -> dict:
        r, due = self.r, aware(self.r.due_at)
        left = (due - self.now).total_seconds() / 3600
        return {"id": r.id, "kind": r.kind, "kind_name": KINDS.get(r.kind, r.kind), "ref": r.ref,
                "received_at": aware(r.received_at).isoformat(), "due_at": due.isoformat(),
                "status": r.status, "overdue": r.status == OPEN and left < 0,
                "hours_left": round(left, 1) if r.status == OPEN else None,
                "done_at": aware(r.done_at).isoformat() if r.done_at else None, "done_by": r.done_by,
                "done_ref": r.done_ref, "created_by": r.created_by}


def listing(db: Session, user: User, p: Project, now: datetime | None = None) -> dict:
    now = now or utcnow()
    rows = db.scalars(select(ClientRequest).where(ClientRequest.project_id == p.id)
                      .order_by(ClientRequest.status.desc(), ClientRequest.due_at, ClientRequest.id)).all()
    m = membership(db, p.id, user.id)
    return {"tier": p.tier, "manager": m is not None and m.project_role == PROJECT_MANAGER,
            "kinds": KINDS, "requests": [View(r, aware(now)).out() for r in rows],
            "documents_on_server": documents_on_server(db, p)}


def documents_on_server(db: Session, p: Project) -> int:
    """服务器上还留着原件的客户资料份数（改严格保护后须逐份标“仅现场使用”）。"""
    return db.scalar(select(func.count()).select_from(ProjectDocument)
                     .where(ProjectDocument.project_id == p.id, ProjectDocument.local_only.is_(False),
                            ProjectDocument.status != "deleted")) or 0


def register(db: Session, user: User, p: Project, kind: str, ref: str, received_at: datetime,
             now: datetime | None = None) -> ClientRequest:
    action = "project.client_request"
    _manager(db, user, p, action)
    if kind not in KINDS:
        raise RequestError(422, "不支持的要求类别（提前删除请走“资料删除”）")
    now = aware(now or utcnow())
    received_at = aware(received_at)
    if received_at > now + timedelta(minutes=5):
        raise RequestError(422, "收到或发现时间不能晚于现在")
    ref = _clean_ref(db, user, p, action, ref, "客户通知文号或事件编号")
    r = ClientRequest(project_id=p.id, kind=kind, ref=ref, received_at=received_at, due_at=due_of(kind, received_at),
                      status=OPEN, created_by=user.username, created_at=now)
    db.add(r)
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, id=r.id, kind=kind,
                 received_at=received_at.isoformat(), due_at=aware(r.due_at).isoformat())
    db.commit()
    return r


def register_misfiled(db: Session, user: User, p: Project, evidence_code: str,
                      now: datetime | None = None) -> ClientRequest:
    """删除证据时勾“客户误交”：删除已由录入人或项目经理完成，这里登记“告知客户”这一步，交项目经理 24 小时内落实。"""
    now = aware(now or utcnow())
    r = ClientRequest(project_id=p.id, kind="misfiled", ref=evidence_code, received_at=now,
                      due_at=due_of("misfiled", now), status=OPEN, created_by=user.username, created_at=now)
    db.add(r)
    db.flush()
    audit.record(db, actor=user.username, action="project.client_request", result="allowed", project_code=p.code,
                 id=r.id, kind="misfiled", evidence=evidence_code, due_at=aware(r.due_at).isoformat())
    db.commit()
    return r


def _get(db: Session, p: Project, rid: int) -> ClientRequest:
    r = db.get(ClientRequest, rid)
    if r is None or r.project_id != p.id:
        raise RequestError(404, "没有这条要求")
    return r


def complete(db: Session, user: User, p: Project, rid: int, done_ref: str, now: datetime | None = None) -> ClientRequest:
    """登记落实。改严格保护须先改档；不参与经验积累须先关掉回流；安全事件写通知方式与凭证。"""
    action = "project.client_request.done"
    _manager(db, user, p, action)
    r = _get(db, p, rid)
    if r.status == DONE:
        raise RequestError(409, "这条要求已落实")
    if r.kind == "to_strict" and p.tier != "strict":
        raise RequestError(409, "项目还是标准保护：请先“改为严格保护”，改档后自动落实")
    if r.kind == "opt_out" and p.flowback_allowed:
        raise RequestError(409, "项目仍允许经验回流：请先在收尾页把“客户同意回流”关掉")
    if r.kind == "misfiled" and db.scalar(select(Evidence.id).where(Evidence.project_id == p.id, Evidence.code == r.ref,
                                                                    Evidence.deleted_at.is_(None))) is not None:
        raise RequestError(409, f"{r.ref} 还没删除：请先在资料页删除（勾“客户误交”），再登记已告知客户")
    label = "通知方式与凭证编号" if r.kind in HOURS_24 else "落实凭证（文号或记录编号）"
    done_ref = _clean_ref(db, user, p, action, done_ref, label)
    now = aware(now or utcnow())
    _close(r, user.username, done_ref, now)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, id=r.id, kind=r.kind,
                 overdue=now > aware(r.due_at))
    db.commit()
    return r


def _close(r: ClientRequest, by: str, done_ref: str, now: datetime) -> None:
    r.status, r.done_at, r.done_by, r.done_ref = DONE, now, by, done_ref


def change_tier(db: Session, user: User, p: Project, ref: str, now: datetime | None = None) -> dict:
    """标准保护 → 严格保护（客户书面要求，届时签《数据处理计划》）。即时生效；严格保护不回退。"""
    action = "project.tier_change"
    _manager(db, user, p, action)
    if p.tier == "strict":
        raise RequestError(409, "项目已是严格保护（严格保护不能改回标准保护）")
    ref = _clean_ref(db, user, p, action, ref, "客户通知文号")
    now = aware(now or utcnow())
    p.tier, p.flowback_allowed = "strict", False
    closed = 0
    for r in db.scalars(select(ClientRequest).where(ClientRequest.project_id == p.id, ClientRequest.kind == "to_strict",
                                                    ClientRequest.status == OPEN)):
        _close(r, user.username, ref, now)
        closed += 1
    left = documents_on_server(db, p)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 tier="strict", closed=closed, documents_on_server=left)
    db.commit()
    return {"tier": p.tier, "closed": closed, "documents_on_server": left}


# ---- 访问记录摘要 ----

def access_summary(db: Session, user: User, p: Project, since: date | None = None, until: date | None = None) -> list[dict]:
    """按日期（北京时间）× 账号 × 操作类别计数，只用审计元数据，不含详情。"""
    _manager(db, user, p, "project.access_summary")
    stmt = select(AuditLog.at, AuditLog.actor, AuditLog.action, AuditLog.result).where(AuditLog.project_code == p.code)
    if since:
        stmt = stmt.where(AuditLog.at >= datetime.combine(since, time.min, tzinfo=BJ))
    if until:
        stmt = stmt.where(AuditLog.at < datetime.combine(until + timedelta(days=1), time.min, tzinfo=BJ))
    c: Counter[tuple[str, str, str, bool]] = Counter()
    for at, actor, act, result in db.execute(stmt):
        c[(aware(at).astimezone(BJ).date().isoformat(), actor, action_name(act),
           result in ("denied", "blocked"))] += 1
    return [{"date": d, "actor": a, "category": cat, "denied": den, "count": n}
            for (d, a, cat, den), n in sorted(c.items())]


def _cell(v: str) -> str:
    """CSV 单元格以 = + - @ 等开头时加单引号，防表格软件当公式执行（#1124 W-14）。"""
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def access_csv(db: Session, user: User, p: Project, since: date | None = None, until: date | None = None) -> str:
    rows = access_summary(db, user, p, since, until)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["项目代号", "日期（北京时间）", "账号", "操作类别", "是否被拒绝或拦截", "次数"])
    for r in rows:
        w.writerow([p.code, r["date"], _cell(r["actor"]), _cell(r["category"]), "是" if r["denied"] else "否", r["count"]])
    audit.record(db, actor=user.username, action="project.access_summary", result="allowed", project_code=p.code,
                 rows=len(rows), since=since.isoformat() if since else "", until=until.isoformat() if until else "")
    db.commit()
    return "﻿" + buf.getvalue()


# ---- 我的任务：期限跟踪与超期升级 ----

def open_for(db: Session, project_ids: set[int]) -> list[ClientRequest]:
    if not project_ids:
        return []
    return list(db.scalars(select(ClientRequest).where(ClientRequest.project_id.in_(project_ids),
                                                       ClientRequest.status == OPEN).order_by(ClientRequest.due_at)))


def overdue(db: Session, now: datetime | None = None) -> list[ClientRequest]:
    now = aware(now or utcnow())
    return [r for r in db.scalars(select(ClientRequest).join(Project, Project.id == ClientRequest.project_id)
                                  .where(ClientRequest.status == OPEN, Project.deleted_at.is_(None))
                                  .order_by(ClientRequest.due_at))
            if aware(r.due_at) < now]
