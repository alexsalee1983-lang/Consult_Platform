"""审计日志查询与哈希链校验：只有安全审计员能调用。审计员只读，没有任何修改接口。

六期 A151：GET /api/audit/deletions 删除记录只读列表（编号、项目代号、类型、日期、发起人/确认人、是否逾期、
备份清除期限；不含文号、计数和资料内容），规则见 app/project/deletion_records.py。

六期 A152（#967）：
GET /api/audit/meta    操作类别前缀、结果取值、操作中文名、详情键名（app/core/audit_names.py），页面下拉与中文化用
GET /api/audit/export  按当前筛选导出 CSV（字段同列表，详情只有元数据、不含原文），导出本身记 audit.export
GET /api/audit/status  最近一次自动校验（worker 每小时）与未解除的校验失败（红条；同时给业务负责人推任务卡）
GET /api/audit/heads   最近几次备份记下的链头，页面下拉选一个自动比对

六期 #2009（60-v10 auditlog）：GET /api/audit/trend 近 7 天事件按类别（登录与权限、网关调用、机密级命中、规则与删除），
北京时间逐日计数，只给计数。

六期 #2448（60-v10 auditlog）：列表、导出与 GET /api/audit/count 支持快捷分段 seg（guard 机密级命中 / rules 规则变更 /
delete 删除，口径同 trend 的机密级命中与规则与删除），count 只回 {"total": N}，给事件表标题条“共 N 条”。

六期 D37（#1142，负责人选 A）：GET /api/audit/chain-status 给业务负责人的只读入口（审计员也可），
只回哈希链状态与失败条目摘要（同 /audit/status，不含记录原文）；（#1236 只读页 /audit/chain 下线，前端暂无调用方，失败卡在“我的任务”里自带摘要）。
"""
import csv
import io
import json
from dataclasses import asdict
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from ..core import audit, audit_names
from ..core.db import utcnow
from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import PROJECT_LEAD, SECURITY_AUDITOR, require_any, require_auditor
from ..models import AuditLog, User
from ..project import deletion_records
from ..schemas import AuditOut

router = APIRouter(prefix="/api", tags=["audit"], dependencies=[Depends(require_auditor)])
chain_router = APIRouter(prefix="/api", tags=["audit"], dependencies=[Depends(require_any(PROJECT_LEAD, SECURITY_AUDITOR))])


class VerifyOut(BaseModel):
    ok: bool
    checked: int
    legacy: int
    head_id: int | None
    head_hash: str | None
    error_id: int | None
    error: str


_RESULT_PATTERN = "^(" + "|".join(v for v, _, _ in audit_names.RESULTS) + ")$"


class Filters(BaseModel):
    actor: str | None = None
    action: str | None = None
    result: str | None = None
    project_code: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    seg: str | None = None


def filters(
    actor: str | None = Query(None, max_length=64),
    action: str | None = Query(None, max_length=32, description="前缀匹配，如 auth. 或 user."),
    result: str | None = Query(None, pattern=_RESULT_PATTERN, description="结果取值，见 /api/audit/meta"),
    project_code: str | None = Query(None, max_length=32),
    since: datetime | None = None,
    until: datetime | None = None,
    seg: str | None = Query(None, pattern="^(guard|rules|delete)$", description="快捷分段：机密级命中 / 规则变更 / 删除"),
) -> Filters:
    return Filters(actor=actor, action=action, result=result, project_code=project_code, since=since, until=until,
                   seg=seg)


def _seg_cond(seg: str):
    from sqlalchemy import or_

    from .admin import guard_hit

    a = AuditLog.action
    return {
        "guard": (AuditLog.result == "blocked") & guard_hit(),
        "rules": or_(a.startswith("config."), a.like("kb.rule%")),
        "delete": or_(a.startswith("project.deletion."), a.startswith("disposal.")),
    }[seg]


def _where(stmt: Select, f: Filters) -> Select:
    actor, action, result, project_code, since, until = f.actor, f.action, f.result, f.project_code, f.since, f.until
    if actor:
        stmt = stmt.where(AuditLog.actor == actor)
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action, autoescape=True))
    if result:
        stmt = stmt.where(AuditLog.result == result)
    if project_code:
        stmt = stmt.where(AuditLog.project_code == project_code)
    if since:
        stmt = stmt.where(AuditLog.at >= since)
    if until:
        stmt = stmt.where(AuditLog.at < until)
    if f.seg:
        stmt = stmt.where(_seg_cond(f.seg))
    return stmt


@router.get("/audit", response_model=list[AuditOut])
def query_audit(
    db: Session = Depends(get_db),
    f: Filters = Depends(filters),
    before_id: int | None = Query(None, description="翻页：只返回 id 小于它的记录"),
    limit: int = Query(50, ge=1, le=500),
):
    stmt = _where(select(AuditLog), f)
    if before_id:
        stmt = stmt.where(AuditLog.id < before_id)
    return db.scalars(stmt.order_by(AuditLog.id.desc()).limit(limit)).all()


@router.get("/audit/count")
def count_audit(db: Session = Depends(get_db), f: Filters = Depends(filters)) -> dict:
    from sqlalchemy import func

    return {"total": db.scalar(_where(select(func.count(AuditLog.id)), f)) or 0}


# (键, 中文, 条件)：登录与权限含越权被拒；规则与删除含规则提议/审批、知识规则变更、资料删除与数据处置。
def _trend_cats() -> list[tuple[str, str, object]]:
    from sqlalchemy import or_

    from .admin import guard_hit

    a = AuditLog.action
    return [
        ("auth", "登录与权限", or_(a.startswith("auth."), a.startswith("user."), AuditLog.result == "denied")),
        ("llm", "网关调用", a.startswith("llm.")),
        ("guard", "机密级命中", (AuditLog.result == "blocked") & guard_hit()),
        ("rules", "规则与删除", or_(a.startswith("config."), a.like("kb.rule%"),
                                a.startswith("project.deletion."), a.startswith("disposal."))),
    ]


@router.get("/audit/trend")
def trend(db: Session = Depends(get_db)) -> dict:
    from .admin import BJ, _daily, bj_week

    starts = bj_week()
    return {"days": [(d + BJ).strftime("%m-%d") for d in starts],
            "series": [{"key": k, "label": label, "values": _daily(db, AuditLog.at, starts, cond)}
                       for k, label, cond in _trend_cats()]}


@router.get("/audit/meta")
def meta() -> dict:
    return {"prefixes": [{"value": v, "label": label} for v, label in audit_names.PREFIXES],
            "results": [{"value": v, "label": label, "tone": tone} for v, label, tone in audit_names.RESULTS],
            "names": audit_names.NAMES, "detail_keys": audit_names.DETAIL_KEYS}


EXPORT_MAX = 50_000
CSV_HEAD = ["编号", "时间", "操作人", "操作", "操作代码", "结果", "项目", "详情（不含原文）", "哈希"]


@router.get("/audit/export")
def export(db: Session = Depends(get_db), f: Filters = Depends(filters), user: User = Depends(current_user)) -> Response:
    """按当前筛选导出 CSV（最多 EXPORT_MAX 行，新的在前）；字段同列表，详情本来就只有长度、哈希、类别等元数据。"""
    rows = db.scalars(_where(select(AuditLog), f).order_by(AuditLog.id.desc()).limit(EXPORT_MAX)).all()
    label = {v: lab for v, lab, _ in audit_names.RESULTS}
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_HEAD)
    for r in rows:
        w.writerow([r.id, r.at.isoformat(), r.actor, audit_names.name(r.action), r.action, label.get(r.result, r.result),
                    r.project_code, r.detail, r.hash or "链前"])
    audit.record(db, actor=user.username, action="audit.export", result="allowed", rows=len(rows),
                 filters={k: (v.isoformat() if isinstance(v, datetime) else v)
                          for k, v in f.model_dump(exclude_none=True).items()})
    stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''audit-{stamp}.csv",
                             "Cache-Control": "no-store"})


class VerifyBrief(BaseModel):
    at: datetime
    ok: bool
    actor: str
    checked: int | None = None
    head_id: int | None = None
    error_id: int | None = None


class StatusOut(BaseModel):
    auto: VerifyBrief | None          # 最近一次自动校验（worker）
    alert: VerifyBrief | None         # 最近一次校验（自动或人工）失败且之后没有通过的校验：页面红条


def _brief(row: AuditLog | None) -> VerifyBrief | None:
    if row is None:
        return None
    d = json.loads(row.detail or "{}")
    return VerifyBrief(at=row.at, ok=row.result != "error", actor=row.actor, checked=d.get("checked"),
                       head_id=d.get("head_id"), error_id=d.get("error_id"))


@router.get("/audit/status", response_model=StatusOut)
def status(db: Session = Depends(get_db)) -> StatusOut:
    auto = db.scalar(select(AuditLog).where(AuditLog.action == audit.VERIFY_ACTION, AuditLog.actor == audit.AUTO_ACTOR,
                                            AuditLog.at >= utcnow() - timedelta(days=audit.ALERT_DAYS))
                     .order_by(AuditLog.id.desc()).limit(1))
    return StatusOut(auto=_brief(auto), alert=_brief(audit.chain_alert(db)))


@chain_router.get("/audit/chain-status", response_model=StatusOut)
def chain_status(db: Session = Depends(get_db)) -> StatusOut:
    """业务负责人只读：哈希链状态与失败条目摘要，与审计员页红条同源。"""
    return status(db)


class HeadOut(BaseModel):
    at: datetime
    stamp: str
    head_id: int | None
    head_hash: str


@router.get("/audit/heads", response_model=list[HeadOut])
def heads(db: Session = Depends(get_db)) -> list[HeadOut]:
    """最近几次备份记下的链头（scripts/backup.sh 经 backup-record --head-hash 写入）；没记哈希的旧备份不列。"""
    out: list[HeadOut] = []
    for r in db.scalars(select(AuditLog).where(AuditLog.action == "backup.create").order_by(AuditLog.id.desc()).limit(20)):
        d = json.loads(r.detail or "{}")
        if isinstance(d.get("head_hash"), str) and len(d["head_hash"]) == 64:
            out.append(HeadOut(at=r.at, stamp=d.get("stamp", ""), head_id=d.get("head_id"), head_hash=d["head_hash"]))
        if len(out) >= 5:
            break
    return out


@router.get("/audit/verify", response_model=VerifyOut)
def verify(expect_head: str | None = Query(None, min_length=64, max_length=64, pattern="^[0-9a-f]{64}$",
                                           description="之前记下的链头哈希，校验它仍在链上"),
           db: Session = Depends(get_db), user: User = Depends(current_user)):
    r = audit.verify_chain(db, expect_head)
    audit.record(db, actor=user.username, action=audit.VERIFY_ACTION, result="allowed" if r.ok else "error",
                 checked=r.checked, head_id=r.head_id, error_id=r.error_id)
    return VerifyOut(**asdict(r))


class DeletionRecordOut(BaseModel):
    id: int
    project_code: str
    kind: str
    kind_name: str
    status: str
    status_name: str
    requested_on: date | None
    due_by: date
    completed_on: date | None
    requested_by: str
    confirmed_by: str
    same_person: bool
    overdue: bool
    backups_purged_by: date | None


@router.get("/audit/deletions", response_model=list[DeletionRecordOut])
def deletion_records_list(db: Session = Depends(get_db)):
    return deletion_records.audit_rows(db)
