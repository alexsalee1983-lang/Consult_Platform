"""需求页后端（五期 A73）。要求业务角色；只有项目成员能看，非成员和别的项目的变更单一律 404。

GET  /api/projects/{code}/change-orders                 变更单清单（四期 A40 回填起草后落库）
POST /api/projects/{code}/change-orders/{oid}/decide    项目经理处理变更单：confirm / agreement_signed / reject（其他成员 403）
GET  /api/projects/{code}/decisions                     决定记录：签署、已处理的确认卡、项目经理处理过的变更单
GET  /api/projects/{code}/revision-instructions         修订指令四路汇总：签署人退回、客户意见、上游变更、顾问对话
规则见 app/project/requirements.py。
"""
from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import requirements as svc

router = APIRouter(prefix="/api/projects", tags=["requirements"], dependencies=[Depends(require_business)])


class DecideIn(BaseModel):
    decision: str = Field(max_length=32)
    comment: str = Field(default="", max_length=svc.MAX_COMMENT * 2)


def _raise(e: svc.RequirementError) -> NoReturn:
    raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/change-orders")
def change_orders(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    blocked = svc.decide_blocked(db, p, user)
    return {"items": [{**svc.change_order_out(o), **svc.change_order_actions(o, blocked)}
                      for o in svc.list_change_orders(db, p)]}


@router.post("/{code}/change-orders/{oid}/decide")
def decide(code: str, oid: int, body: DecideIn, db: Session = Depends(get_db),
           user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    o = svc.get_change_order(db, p, oid)
    if o is None:
        raise HTTPException(404, "变更单不存在")
    try:
        o = svc.decide(db, user, p, o, body.decision, body.comment)
        return {**svc.change_order_out(o), **svc.change_order_actions(o, svc.decide_blocked(db, p, user))}
    except svc.RequirementError as e:
        _raise(e)


@router.get("/{code}/decisions")
def decisions(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {"items": svc.decisions(db, p)}


@router.get("/{code}/revision-instructions")
def revision_instructions(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return svc.revision_instructions(db, p)
