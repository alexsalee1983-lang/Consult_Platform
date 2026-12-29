"""项目资料删除（M4 ②）：规则见 app/project/deletion.py。

业务负责人（project_lead 角色，不必是项目成员）：
GET  /api/deletions?status=open|done|cancelled|all   删除确认队列（只有代号、档位、日期和计数）
GET  /api/deletions/export?project=               导出已完成的删除记录 Word（六期 A151，只含编号、日期、计数、确认人、备份清除日期）
GET  /api/deletions/{id}/certificate                 #1170 删除确认书 Word（终确认后；业务负责人；导出经 client_files 登记）
GET  /api/deletions/{id}/certificate/exports         #1170 删除确认书的外发登记（负责人、安全审计员只读）
GET  /api/deletions/{id}                             申请详情；待确认时附将删除的计数，完成后附删除记录
POST /api/deletions/{id}/confirm                     确认删除：必须选经验回流情况（已回流填投料编号）
POST /api/deletions/{id}/signed                      #2046 登记客户签收删除确认书的日期（终确认后；可更正）
POST /api/deletions/{id}/cancel                      撤销提前删除申请（写理由）；到期申请不能撤销
项目成员：
GET  /api/projects/{code}/deletions                  本项目的删除申请
POST /api/projects/{code}/deletions                  客户书面要求提前删除（项目经理）
PUT  /api/projects/{code}/flowback                   “客户不同意回流”标记（项目经理）
六期 A166 两步确认：
GET  /api/projects/{code}/deletions/closing          收尾顺序（验收 → 复盘 → 归档）、处置分工链、当前申请与确认书编号
POST /api/projects/{code}/deletions/closing          处置节点发起删除（项目经理，输代号 + 勾声明；前三步未完成 409）
确认接口另带 project_code + declared（终确认再输代号 + 勾声明）；安全审计员可只读 GET /api/deletions 与详情。
"""
from datetime import date, datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, object_session

from ..core import clock
from ..core import audit
from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import BUSINESS_ROLES, SECURITY_AUDITOR, project_for_member, require_any, require_business
from ..models import ProjectDeletion, User
from ..project import client_files
from ..project import deletion as svc
from ..project import deletion_records as records

router = APIRouter(prefix="/api", tags=["deletions"])
BIZ = [Depends(require_business)]
VIEW = [Depends(require_any(*BUSINESS_ROLES, SECURITY_AUDITOR))]     # 安全审计员只读


class DeletionOut(BaseModel):
    id: int
    project_code: str
    tier: str
    kind: str
    status: str
    requested_by: str
    requested_at: datetime
    request_ref: str
    received_on: date | None
    due_by: date
    overdue: bool
    confirmed_by: str
    confirmed_at: datetime | None
    flowback: str
    flowback_refs: list[int]
    flowback_allowed: bool
    flowback_suggested: list[int] = []     # 待确认时预填的投料编号（二期 P16）
    cancelled_by: str
    cancel_reason: str
    completed_at: datetime | None
    counts: dict
    allowed_actions: list[str] = []        # 六期 F1：当前用户可执行的操作，blocked_reason 为不能做的原因
    blocked_reason: str = ""
    certificate_no: str = ""               # 删除确认书编号（终确认后生成，待客户签收）
    certificate_status: str = ""           # #2046：""（未终确认）/ 待客户签收 / 已签收
    signed_on: date | None = None          # #2046：客户签收日


class DeletionDetail(DeletionOut):
    pending_counts: dict = {}
    record: dict | None = None


class EarlyIn(BaseModel):
    request_ref: str = Field(max_length=64)
    received_on: date


class ConfirmIn(BaseModel):
    flowback: str = Field(pattern="^(done|none|client_refused)$")
    flowback_refs: list[int] = Field(default_factory=list, max_length=svc.MAX_FLOWBACK_REFS)
    project_code: str = Field("", max_length=64)     # 终确认：再输项目代号
    declared: bool = False                           # 终确认：勾确认声明


class ClosingIn(BaseModel):
    project_code: str = Field(max_length=64)
    declared: bool = False


class SignedIn(BaseModel):
    signed_on: date


class CancelIn(BaseModel):
    reason: str = Field(max_length=200)


class FlowbackIn(BaseModel):
    allowed: bool


def _out(d: ProjectDeletion, cls=DeletionOut, user: User | None = None):
    p = d.project
    acts = svc.actions(d, user) if user is not None else {}
    return cls(id=d.id, project_code=p.code, tier=p.tier, kind=d.kind, status=d.status, requested_by=d.requested_by,
               requested_at=d.requested_at, request_ref=d.request_ref, received_on=d.received_on, due_by=d.due_by,
               overdue=d.status in svc.OPEN and clock.today() > d.due_by, confirmed_by=d.confirmed_by,
               confirmed_at=d.confirmed_at, flowback=d.flowback, flowback_refs=d.flowback_refs or [],
               flowback_allowed=p.flowback_allowed, cancelled_by=d.cancelled_by, cancel_reason=d.cancel_reason,
               completed_at=d.completed_at, counts=d.counts or {}, certificate_no=svc.certificate_no(d),
               certificate_status=svc.certificate_status(d), signed_on=d.signed_on,
               flowback_suggested=(svc.flowback_suggested(object_session(d), p)
                                   if d.status == svc.PENDING else []), **acts)


def _err(e: svc.DeletionError):
    return HTTPException(e.status, e.detail)


@router.get("/deletions", response_model=list[DeletionOut], dependencies=VIEW)
def queue(status: str = Query("open", pattern="^(open|pending|confirmed|done|cancelled|all)$"),
          db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        return [_out(d, user=user) for d in svc.list_for_lead(db, user, status)]
    except svc.DeletionError as e:
        raise _err(e) from None


@router.get("/deletions/export")
def export_records(project: str | None = Query(None, max_length=32), db: Session = Depends(get_db),
                   user: User = Depends(current_user)) -> Response:
    try:
        rows = records.export_records(db, user, project)
    except records.RecordsError as e:
        raise HTTPException(e.status, e.detail) from None
    data = records.export_docx(rows)
    audit.record(db, actor=user.username, action=records.EXPORT_ACTION, result="allowed", project_code=project or "",
                 rows=len(rows), ids=[d.id for d in rows], size=len(data), sha256=records.digest(data)[:16])
    name = f"删除记录-{project or '全部'}.docx"
    return Response(data, media_type=records.DOCX,
                    headers={"Content-Disposition": f"attachment; filename=\"deletion-records.docx\"; "
                             f"filename*=UTF-8''{quote(name)}", "Cache-Control": "no-store"})


@router.get("/deletions/{deletion_id}/certificate", dependencies=VIEW)
def certificate(deletion_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    try:
        d = svc.get_for_lead(db, user, deletion_id, "project.deletion.certificate")
        data = records.certificate_docx(d)
    except svc.DeletionError as e:
        raise _err(e) from None
    except records.RecordsError as e:
        raise HTTPException(e.status, e.detail) from None
    no = svc.certificate_no(d)
    return Response(data, media_type=records.DOCX,
                    headers={**client_files.register(db, user, d.project, "deletion", data, ref=d.id),
                             "Content-Disposition": f"attachment; filename=\"{no}.docx\"; "
                             f"filename*=UTF-8''{quote(f'删除确认书-{no}.docx')}", "Cache-Control": "no-store"})


@router.get("/deletions/{deletion_id}/certificate/exports", dependencies=VIEW)
def certificate_exports(deletion_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    try:
        d = svc.get_for_lead(db, user, deletion_id, "project.deletion.view", read_only=True)
    except svc.DeletionError as e:
        raise _err(e) from None
    return client_files.ledger(db, d.project, "deletion", str(d.id))


@router.get("/deletions/{deletion_id}", response_model=DeletionDetail, dependencies=VIEW)
def detail(deletion_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        d = svc.get_for_lead(db, user, deletion_id, "project.deletion.view", read_only=True)
    except svc.DeletionError as e:
        raise _err(e) from None
    out = _out(d, DeletionDetail, user)
    if d.status in svc.OPEN:
        out.pending_counts = svc.pending_counts(db, d.project)
    if d.status == svc.DONE:
        out.record = svc.record(d)
    return out


@router.post("/deletions/{deletion_id}/confirm", response_model=DeletionOut, dependencies=BIZ)
def confirm(deletion_id: int, body: ConfirmIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        return _out(svc.confirm(db, user, deletion_id, body.flowback, body.flowback_refs, body.project_code, body.declared),
                    user=user)
    except svc.DeletionError as e:
        raise _err(e) from None


@router.post("/deletions/{deletion_id}/signed", response_model=DeletionOut, dependencies=BIZ)
def signed(deletion_id: int, body: SignedIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        return _out(svc.register_signed(db, user, deletion_id, body.signed_on), user=user)
    except svc.DeletionError as e:
        raise _err(e) from None


@router.post("/deletions/{deletion_id}/cancel", response_model=DeletionOut, dependencies=BIZ)
def cancel(deletion_id: int, body: CancelIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        return _out(svc.cancel(db, user, deletion_id, body.reason))
    except svc.DeletionError as e:
        raise _err(e) from None


@router.get("/projects/{code}/deletions", response_model=list[DeletionOut], dependencies=BIZ)
def project_deletions(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    return [_out(d) for d in svc.list_for_project(db, p)]


@router.get("/projects/{code}/deletions/closing", dependencies=BIZ)
def closing_state(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return svc.closing_state(db, project_for_member(db, code, user))


@router.post("/projects/{code}/deletions/closing", response_model=DeletionOut, status_code=201, dependencies=BIZ)
def request_closing(code: str, body: ClosingIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    try:
        return _out(svc.request_closing(db, user, p, body.project_code, body.declared))
    except svc.DeletionError as e:
        raise _err(e) from None


@router.post("/projects/{code}/deletions", response_model=DeletionOut, status_code=201, dependencies=BIZ)
def request_early(code: str, body: EarlyIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = project_for_member(db, code, user)
    try:
        return _out(svc.request_early(db, user, p, body.request_ref, body.received_on))
    except svc.DeletionError as e:
        raise _err(e) from None


@router.put("/projects/{code}/flowback", dependencies=BIZ)
def set_flowback(code: str, body: FlowbackIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        svc.set_flowback_allowed(db, user, p, body.allowed)
    except svc.DeletionError as e:
        raise _err(e) from None
    return {"flowback_allowed": p.flowback_allowed}
