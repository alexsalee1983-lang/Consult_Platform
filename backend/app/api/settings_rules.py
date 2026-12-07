"""六期 C2（#917）：设置 · 规则与阈值，统一的负责人审批卡（规则见 app/services/rule_set.py）。

GET  /api/settings/rules                  当前规则集 r#、每项现值与“自 r# 起”、待审批提议、生效历史；知识管理员、咨询业务负责人
POST /api/settings/rules                  提议改规则（必须写理由），一律生成负责人审批卡；知识管理员、咨询业务负责人
POST /api/settings/rules/rollback         回退到某次已生效改动之后（0 = 文件值），同样走审批
GET  /api/settings/approvals              负责人审批卡：规则改动 + 运行层敏感项（原“二次确认”并入）；只给咨询业务负责人
POST /api/settings/approvals/{id}/approve 批准生效；发起人不能批自己的
POST /api/settings/approvals/{id}/reject  驳回，旧值继续生效
"""
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import KNOWLEDGE_ADMIN, PROJECT_LEAD, require_any, roles_of
from ..models import User
from ..services import config_registry, rule_set

router = APIRouter(prefix="/api/settings", tags=["settings"])
lead_only = [Depends(require_any(PROJECT_LEAD))]
rules_roles = [Depends(require_any(PROJECT_LEAD, KNOWLEDGE_ADMIN))]


class RuleChangeIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    values: dict[str, Any] = Field(min_length=1, max_length=40)


class RuleRollbackIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    to_version: int = Field(ge=0)


class ApprovalItem(BaseModel):
    key: str
    label: str
    value: Any = None
    old_value: Any = None


class ApprovalCard(BaseModel):
    id: int
    kind: str                 # rules 规则与阈值 / runtime 运行层敏感项
    title: str
    reason: str
    requested_by: str
    created_at: datetime
    items: list[ApprovalItem]
    eval_gate: str            # 运行层模型、检索改动的回归评测结论（空 = 不需要）


class ApprovalsOut(BaseModel):
    cards: list[ApprovalCard]


def _call(fn, *args) -> dict:
    try:
        v = fn(*args)
    except rule_set.RuleError as e:
        raise HTTPException(e.status, e.message) from None
    return {"id": v.id, "status": v.status, "config_registry_sha": config_registry.effective_sha()}


@router.get("/rules", dependencies=rules_roles)
def rules_view(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    roles = roles_of(db, user.id)
    return {**rule_set.view(db), "can_propose": True, "can_approve": PROJECT_LEAD in roles, "me": user.username}


@router.post("/rules", status_code=201, dependencies=rules_roles)
def rules_propose(body: RuleChangeIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _call(rule_set.propose, db, user.username, body.reason, body.values)


@router.post("/rules/rollback", status_code=201, dependencies=rules_roles)
def rules_rollback(body: RuleRollbackIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _call(rule_set.rollback, db, user.username, body.reason, body.to_version)


@router.get("/approvals", response_model=ApprovalsOut, dependencies=lead_only)
def approvals(db: Session = Depends(get_db)) -> ApprovalsOut:
    return ApprovalsOut(cards=[ApprovalCard(**c) for c in rule_set.pending_cards(db)])


@router.post("/approvals/{version_id}/approve", dependencies=lead_only)
def approve(version_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _call(rule_set.decide, db, user.username, version_id, True)


@router.post("/approvals/{version_id}/reject", dependencies=lead_only)
def reject(version_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _call(rule_set.decide, db, user.username, version_id, False)
