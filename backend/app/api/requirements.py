"""需求页后端（五期 A73）。要求业务角色；只有项目成员能看，非成员和别的项目的变更单一律 404。

GET  /api/projects/{code}/change-orders                 变更登记册：清单 + summary（四期 A40 回填与六期 A125“记为变更”）
POST /api/projects/{code}/change-orders                 六期 A125：任意页“记为变更”登记（项目成员）
POST /api/projects/{code}/change-orders/{oid}/impact    issue 1688：未关的变更补影响说明（工期、交付件增减）
POST /api/projects/{code}/change-orders/{oid}/decide    项目经理处理：clarify / adjust / formal / confirm / agreement_signed /
                                                         reject（其他成员 403）
GET  /api/projects/{code}/change-orders/{oid}/export.docx  六期 A125：正式变更的变更单 Word（交客户签认，导出记审计）
GET  /api/projects/{code}/changes/{oid}/impact         六期 A227：对照关口 0 锁定的合同要点基线看本条影响（工期、交付件）
GET  /api/projects/{code}/decisions                     决定记录：签署、已处理的确认卡、项目经理处理过的变更单
GET  /api/projects/{code}/revision-instructions         修订指令四路汇总：签署人退回、客户意见、上游变更、顾问对话
规则见 app/project/requirements.py。
"""
from datetime import date
from typing import NoReturn
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core import audit
from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import requirements as svc
from ..project import change_ledger, client_files

router = APIRouter(prefix="/api/projects", tags=["requirements"], dependencies=[Depends(require_business)])


class DecideIn(BaseModel):
    decision: str = Field(max_length=32)
    comment: str = Field(default="", max_length=svc.MAX_COMMENT * 2)
    signed_on: date | None = None                                     # issue 1688：补签签回日期与签署人（客户角色键）
    signer: str = Field(default="", max_length=32)


class ImpactIn(BaseModel):
    duration_days: int | None = None
    deliverables_add: list[str] = Field(default_factory=list, max_length=40)
    deliverables_remove: list[str] = Field(default_factory=list, max_length=40)


class RegisterIn(BaseModel):
    request: str = Field(max_length=svc.MAX_REQUEST * 2)
    kind: str = Field(max_length=16)
    origin: str = Field(default="", max_length=svc.MAX_ORIGIN * 2)
    weeks: int | None = None
    affects: list[str] = Field(default_factory=list, max_length=20)
    commercial: bool = False
    duration_days: int | None = None                                  # 六期 A227：影响只记工期（天）与交付件增减
    deliverables_add: list[str] = Field(default_factory=list, max_length=40)
    deliverables_remove: list[str] = Field(default_factory=list, max_length=40)


def _raise(e: svc.RequirementError) -> NoReturn:
    raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/change-orders")
def change_orders(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    blocked = svc.decide_blocked(db, p, user)
    base = svc.baseline(db, p)
    signed = svc.signed_map(db, p)
    return {"items": [{**svc.change_order_out(o, base), **svc.change_order_actions(o, blocked),
                       "signed": signed.get(str(o.id))}
                      for o in svc.list_change_orders(db, p)], "summary": svc.summary(db, p, mandays=False),
            "signers": svc.signers()}


@router.post("/{code}/change-orders/{oid}/impact")
def update_impact(code: str, oid: int, body: ImpactIn, db: Session = Depends(get_db),
                  user: User = Depends(current_user)) -> dict:
    """issue 1688：已登记、未关的变更事后补影响说明（工期、交付件增减），项目成员可补。"""
    p = project_for_member(db, code, user)
    o = svc.get_change_order(db, p, oid)
    if o is None:
        raise HTTPException(404, "变更条目不存在")
    try:
        o = svc.update_impact(db, user, p, o, body.duration_days, body.deliverables_add, body.deliverables_remove)
    except svc.RequirementError as e:
        _raise(e)
    return {**svc.change_order_out(o), **svc.change_order_actions(o, svc.decide_blocked(db, p, user))}


@router.post("/{code}/change-orders")
def register(code: str, body: RegisterIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        o = svc.register(db, user, p, body.request, body.kind, body.origin, body.weeks, body.affects, body.commercial,
                         body.duration_days, body.deliverables_add, body.deliverables_remove)
    except svc.RequirementError as e:
        _raise(e)
    return {**svc.change_order_out(o), **svc.change_order_actions(o, svc.decide_blocked(db, p, user))}


@router.get("/{code}/changes/{oid}/impact")
def impact(code: str, oid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    o = svc.get_change_order(db, p, oid)
    if o is None:
        raise HTTPException(404, "变更条目不存在")
    return change_ledger.impact(db, p, o)


@router.get("/{code}/change-orders/{oid}/export.docx")
def export_order(code: str, oid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Response:
    p = project_for_member(db, code, user)
    o = svc.get_change_order(db, p, oid)
    if o is None:
        raise HTTPException(404, "变更单不存在")
    try:
        data = svc.export_docx(db, p, o)
    except svc.RequirementError as e:
        _raise(e)
    audit.record(db, actor=user.username, action="change_order.export", result="allowed", project_code=p.code,
                 change_order=o.id, status=o.status, size=len(data), sha256=svc.digest(data)[:16])
    db.commit()
    name = f"{p.code}-变更单-CO-{o.id}.docx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={**client_files.register(db, user, p, "change_order", data, o.id),
                             "Content-Disposition": f"attachment; filename=\"{p.code}-CO-{o.id}.docx\"; "
                             f"filename*=UTF-8''{quote(name)}", "Cache-Control": "no-store"})


@router.post("/{code}/change-orders/{oid}/decide")
def decide(code: str, oid: int, body: DecideIn, db: Session = Depends(get_db),
           user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    o = svc.get_change_order(db, p, oid)
    if o is None:
        raise HTTPException(404, "变更单不存在")
    try:
        o = svc.decide(db, user, p, o, body.decision, body.comment, body.signed_on, body.signer)
        return {**svc.change_order_out(o), **svc.change_order_actions(o, svc.decide_blocked(db, p, user))}
    except svc.RequirementError as e:
        _raise(e)


@router.get("/{code}/revision-instructions")
def revision_instructions(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return svc.revision_instructions(db, p)
