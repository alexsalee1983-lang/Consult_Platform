"""六期 C2（#917）：设置 · 规则与阈值，统一的负责人审批卡（规则见 app/services/rule_set.py）。

GET  /api/settings/rules                  当前规则集 r#、每项现值与“自 r# 起”、待审批提议、生效历史、可写率默认组合；项目经理只读
POST /api/settings/rules                  提议改规则（必须写理由），一次提议只出一张负责人审批卡；知识管理员
POST /api/settings/rules/rollback         回退到某次已生效改动之后（0 = 文件值），同样走审批
POST /api/settings/rules/writable-default 可写率默认组合（产品 × 行业 × 地域）；业务负责人写理由直接设定，升 r#
POST /api/settings/rules/fieldlist       A234（#1534）：提议改全景字段清单（产品 × 维度 + 理由），出负责人审批卡，只采纳不自动生效；知识管理员
54-v4（#917 分诊）：项目经理只读可进；知识管理员提议；业务负责人审批（不直接提议）。
GET  /api/settings/approvals              负责人审批卡：规则改动 + 运行层敏感项（原“二次确认”并入）；只给业务负责人
POST /api/settings/approvals/{id}/approve 批准生效；发起人不能批自己的
POST /api/settings/approvals/{id}/reject  驳回，旧值继续生效
"""
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import KNOWLEDGE_ADMIN, PROJECT_LEAD, PROJECT_MANAGER, require_any, roles_of
from ..models import ProjectMember, User
from ..services import config_registry, rule_set

router = APIRouter(prefix="/api/settings", tags=["settings"])
lead_only = [Depends(require_any(PROJECT_LEAD))]
propose_only = [Depends(require_any(KNOWLEDGE_ADMIN))]


class RuleChangeIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    values: dict[str, Any] = Field(min_length=1, max_length=40)


class RuleRollbackIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    to_version: int = Field(ge=0)


class WritableDefaultIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    product: str = Field(default="", max_length=32)
    industry: str = Field(default="", max_length=32)
    region: str = Field(default="", max_length=32)


class FieldListIn(BaseModel):
    product: str = Field(min_length=1, max_length=32)
    dimension: str = Field(min_length=1, max_length=32)
    reason: str = Field(min_length=1, max_length=500)


class ApprovalItem(BaseModel):
    key: str
    label: str
    value: Any = None
    old_value: Any = None
    sensitive: bool = False   # #1152 D35：保留期缩短等敏感项


class ApprovalCard(BaseModel):
    id: int
    kind: str                 # rules 规则与阈值 / runtime 运行层敏感项 / role 角色授予 / ontology 本体升版（#1238）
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


@router.get("/rules")
def rules_view(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    roles = roles_of(db, user.id)
    lead, km = PROJECT_LEAD in roles, KNOWLEDGE_ADMIN in roles
    pm = db.scalar(select(ProjectMember.user_id).where(ProjectMember.user_id == user.id,
                                                       ProjectMember.project_role == PROJECT_MANAGER).limit(1))
    if not (lead or km or pm is not None):
        raise HTTPException(403, "规则与阈值只给项目经理（只读）、知识管理员、业务负责人")
    mode = "approve" if lead else "propose" if km else "readonly"
    from ..kb import autopublish

    return {**rule_set.view(db), "guard_samples": autopublish.guard_samples(db), "mode": mode, "can_propose": km, "can_approve": lead, "can_set_default": lead,
            "me": user.username}


@router.post("/rules/writable-default", status_code=201, dependencies=lead_only)
def rules_writable_default(body: WritableDefaultIn, db: Session = Depends(get_db),
                           user: User = Depends(current_user)) -> dict:
    return _call(rule_set.set_writable_default, db, user.username, body.reason, body.model_dump(exclude={"reason"}))


@router.post("/rules", status_code=201, dependencies=propose_only)
def rules_propose(body: RuleChangeIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _call(rule_set.propose, db, user.username, body.reason, body.values)


@router.post("/rules/rollback", status_code=201, dependencies=propose_only)
def rules_rollback(body: RuleRollbackIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _call(rule_set.rollback, db, user.username, body.reason, body.to_version)


@router.post("/rules/fieldlist", status_code=201, dependencies=propose_only)
def rules_fieldlist(body: FieldListIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """全景字段清单改动走负责人审批卡（模板与产品基线候选同一种卡，批准只记采纳，清单文件随产品配置发版）。"""
    import hashlib

    from ..project import configs, facts
    from ..services import guard, owner_gate

    code, reason = body.product.strip().upper(), body.reason.strip()
    if code not in {p["code"] for p in configs.options()}:
        raise HTTPException(422, "没有这个产品")
    dim = next((d for d in facts.dimensions() if d.key == body.dimension), None)
    if dim is None:
        raise HTTPException(422, "没有这个维度")
    if not reason:
        raise HTTPException(422, "必须填写理由")
    hit = guard.check(reason)
    if hit.blocked:
        raise HTTPException(422, "理由含机密级内容，已拒收：" + hit.labels())
    sig = hashlib.sha256("|".join(("fieldlist", code, dim.key, reason)).encode()).hexdigest()[:16]
    v, created = owner_gate.propose_template(db, user.username, sig, {
        "target": f"{code} 全景字段清单", "trigger": "知识管理员提议", "kind": f"全景字段清单 · {dim.name}",
        "draft": reason, "basis": [], "agent": ""})
    return {"id": v.id, "status": v.status, "created": created}


@router.get("/approvals", response_model=ApprovalsOut, dependencies=lead_only)
def approvals(db: Session = Depends(get_db)) -> ApprovalsOut:
    return ApprovalsOut(cards=[ApprovalCard(**c) for c in rule_set.pending_cards(db)])


@router.post("/approvals/{version_id}/approve", dependencies=lead_only)
def approve(version_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _call(rule_set.decide, db, user.username, version_id, True)


@router.post("/approvals/{version_id}/reject", dependencies=lead_only)
def reject(version_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return _call(rule_set.decide, db, user.username, version_id, False)
