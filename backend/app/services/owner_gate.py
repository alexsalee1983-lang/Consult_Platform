"""六期 上线前 G1（#1238，总成 7.1 敏感项、知识中心定稿 §三.5）：角色授予、本体升版走业务负责人审批卡。

- 存储复用负责人审批卡的版本表（runtime_config_versions / items，与 rule_set 同一做法），不新增表：
  键名加前缀 role:（角色授予）/ onto:（本体升版），一张卡一个版本，status 从 pending 走到 applied / rejected；
  发起人不能批自己的；批准前旧值继续生效。审批入口与规则改动同一个（/api/settings/approvals）。
- **角色授予**：系统管理员给人加角色（含建账号时带的角色）只出卡，批准后才写 user_roles；只减不加的立即生效
  （降权不等审批）。同一账号同时只能有一张待审批的角色卡。批准时账号的角色与提卡时不同（中途被改过）→ 409，须重提。
- **本体升版**：12 统一域复核全部关闭（含改名、驳回即增删域）时，平台出一张本体升版卡（发起人 platform），
  业务负责人批准后才记 kb.ontology_version、本体版本 +1；驳回则本次复核结论不升版。
- **模板 / 产品基线升版候选**（#1485）：知识建设与萃取经 baseline.propose 起草“依据变了”“复盘沉淀”两类候选，
  键名前缀 tpl:；批准只记“采纳”（审计），不自动改模板或产品基线，由知识管理员按版本流程落地；驳回即不采纳。
- 审计只记账号、角色代码、版本号与计数，不记理由原文（只记长度）。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models.runtime_config import RuntimeConfigItem, RuntimeConfigVersion

ROLE, ONTO, TPL = "role:", "onto:", "tpl:"
PREFIXES = (ROLE, ONTO, TPL)
APPLIED, PENDING, REJECTED = "applied", "pending", "rejected"
PLATFORM = "platform"


class GateError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


def _item(db: Session, version_id: int) -> RuntimeConfigItem | None:
    return db.scalar(select(RuntimeConfigItem).where(RuntimeConfigItem.version_id == version_id)
                     .order_by(RuntimeConfigItem.id).limit(1))


def kind_of(db: Session, version_id: int) -> str:
    """该版本是不是本模块的卡：role / onto / 空串。"""
    i = _item(db, version_id)
    if i is None:
        return ""
    return next((k for k, p in (("role", ROLE), ("onto", ONTO), ("tpl", TPL)) if i.key.startswith(p)), "")


def _new(db: Session, actor: str, reason: str, key: str, value: Any, old: Any) -> RuntimeConfigVersion:
    v = RuntimeConfigVersion(reason=reason[:500], status=PENDING, needs_confirm=True, requested_by=actor)
    db.add(v)
    db.flush()
    db.add(RuntimeConfigItem(version_id=v.id, key=key[:64], value=value, old_value=old))
    db.commit()
    return v


def _pending(db: Session, prefix: str) -> list[tuple[RuntimeConfigVersion, RuntimeConfigItem]]:
    return list(db.execute(select(RuntimeConfigVersion, RuntimeConfigItem)
                           .join(RuntimeConfigItem, RuntimeConfigItem.version_id == RuntimeConfigVersion.id)
                           .where(RuntimeConfigVersion.status == PENDING, RuntimeConfigItem.key.like(prefix + "%"))
                           .order_by(RuntimeConfigVersion.id)).tuples())


# ---- 角色授予 ----

def pending_roles(db: Session) -> dict[str, dict[str, Any]]:
    """账号 → 待审批的角色卡（id、批准后的角色）。"""
    return {i.key[len(ROLE):]: {"id": v.id, "roles": list(i.value or [])} for v, i in _pending(db, ROLE)}


def propose_roles(db: Session, actor: str, username: str, current: set[str], want: set[str]) -> RuntimeConfigVersion:
    """出一张角色授予卡：批准后账号角色 = want（current 是提卡时的角色）。调用方已做三权分立检查。"""
    if username in pending_roles(db):
        raise GateError(409, "该账号已有一张待业务负责人审批的角色卡，请等审批后再改")
    from ..core.permissions import ROLE_NAMES

    added = "、".join(ROLE_NAMES.get(r, r) for r in sorted(want - current))
    v = _new(db, actor, f"给 {username} 授予角色：{added}", ROLE + username, sorted(want), sorted(current))
    audit.record(db, actor=actor, action="user.roles_propose", result="queued", target=username, version=v.id,
                 added=sorted(want - current))
    return v


def _apply_roles(db: Session, actor: str, v: RuntimeConfigVersion, i: RuntimeConfigItem) -> None:
    from ..core.permissions import RoleRuleError, roles_of, set_roles
    from ..models import User

    username = i.key[len(ROLE):]
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        raise GateError(404, "账号已不存在")
    if roles_of(db, user.id) != set(i.old_value or []):
        raise GateError(409, "该账号的角色在提卡后被改过，请驳回后由系统管理员重新提交")
    try:
        added, removed = set_roles(db, user, i.value or [], granted_by=v.requested_by)
    except RoleRuleError as e:
        raise GateError(422, str(e)) from None
    audit.record(db, actor=actor, action="user.roles", result="allowed", target=username, version=v.id,
                 requested_by=v.requested_by, added=sorted(added), removed=sorted(removed))


# ---- 本体升版 ----

def pending_ontology(db: Session, sig: str) -> RuntimeConfigVersion | None:
    return next((v for v, i in _pending(db, ONTO) if i.key == ONTO + sig), None)


def propose_ontology(db: Session, sig: str, before: str, detail: dict[str, Any]) -> RuntimeConfigVersion:
    """统一域复核关闭：出本体升版卡（发起人 platform）；同一指纹已有待审批卡时返回它。"""
    old = pending_ontology(db, sig)
    if old is not None:
        return old
    v = _new(db, PLATFORM, str(detail.get("summary") or "本体升版"), ONTO + sig, detail, before)
    audit.record(db, actor=PLATFORM, action="kb.ontology_propose", result="queued", sig=sig, version=v.id,
                 to=detail.get("version"), **{"from": before})
    return v


def _apply_ontology(db: Session, actor: str, v: RuntimeConfigVersion, i: RuntimeConfigItem) -> None:
    from ..kb.expert_signoff import ONTOLOGY_ACTION

    d = dict(i.value or {})
    audit.record(db, actor=actor, action=ONTOLOGY_ACTION, result="ok", sig=i.key[len(ONTO):], approval=v.id, **d)


# ---- 模板 / 产品基线升版候选（#1485） ----

def propose_template(db: Session, actor: str, sig: str, detail: dict[str, Any]) -> tuple[RuntimeConfigVersion, bool]:
    """出一张升版候选卡（待业务负责人审批）；同一指纹已有待审批卡时返回它（created=False）。"""
    old = next((v for v, i in _pending(db, TPL) if i.key == TPL + sig), None)
    if old is not None:
        return old, False
    draft = str(detail.get("draft") or "")
    v = _new(db, actor, f"{detail.get('target')} 升版候选（{detail.get('trigger')} · {detail.get('kind')}）",
             TPL + sig, detail, None)
    audit.record(db, actor=actor, action="template.candidate_propose", result="queued", sig=sig, version=v.id,
                 target=detail.get("target"), trigger=detail.get("trigger"), kind=detail.get("kind"),
                 agent=detail.get("agent"), draft_length=len(draft))
    return v, True


def _apply_template(db: Session, actor: str, v: RuntimeConfigVersion, i: RuntimeConfigItem) -> None:
    d = i.value or {}
    audit.record(db, actor=actor, action="template.candidate_accept", result="ok", sig=i.key[len(TPL):],
                 approval=v.id, target=d.get("target"), requested_by=v.requested_by)


# ---- 卡片与审批 ----

def card(db: Session, v: RuntimeConfigVersion) -> dict[str, Any]:
    """pending_cards 用：标题与改动项（与规则卡同一形状）。"""
    from ..core.permissions import ROLE_NAMES

    i = _item(db, v.id)
    assert i is not None
    if i.key.startswith(ROLE):
        def names(rs: list[str]) -> str:
            return "、".join(ROLE_NAMES.get(r, r) for r in rs) or "无"
        return {"kind": "role", "title": "角色授予（敏感项）",
                "items": [{"key": i.key, "label": f"{i.key[len(ROLE):]} 的系统角色", "value": names(i.value or []),
                           "old_value": names(i.old_value or []), "sensitive": True}]}
    d = i.value or {}
    if i.key.startswith(TPL):
        er = d.get("expert_review") or {}       # 六期 C8：产品专家差异审阅结论（不影响能否批）
        who = f" · 产品专家{'认可' if er.get('decision') == 'accept' else '退回'}" if er else ""
        return {"kind": "template", "title": f"模板与产品基线升版候选（{d.get('trigger', '')}，只采纳不自动生效）",
                "items": [{"key": i.key, "label": f"{d.get('target', '')} · {d.get('kind', '')}{who}",
                           "value": d.get("draft", ""), "old_value": "", "sensitive": False}]}
    return {"kind": "ontology", "title": "本体升版（统一域增删、本体大版本）",
            "items": [{"key": i.key, "label": "本体版本", "value": d.get("version"), "old_value": i.old_value or "",
                       "sensitive": True}]}


def decide(db: Session, actor: str, version_id: int, approve: bool) -> RuntimeConfigVersion:
    v = db.get(RuntimeConfigVersion, version_id)
    i = _item(db, version_id) if v else None
    if v is None or i is None or not i.key.startswith(PREFIXES):
        raise GateError(404, "审批卡不存在")
    if v.status != PENDING:
        raise GateError(409, "该审批卡已处理")
    if v.requested_by == actor:
        raise GateError(403, "发起人不能审批自己提的改动，请由另一位业务负责人审批")
    kind = kind_of(db, version_id)
    if approve:
        {"role": _apply_roles, "onto": _apply_ontology, "tpl": _apply_template}[kind](db, actor, v, i)
    v.status, v.decided_by, v.decided_at = (APPLIED if approve else REJECTED), actor, utcnow()
    db.commit()
    if approve and kind == "onto":           # #2390：本体升版批准即按新本体重算当天知识健康快照（触发重算）
        from ..kb import health_snapshot

        health_snapshot.take(db, actor=actor, refresh=True)
    if not approve:
        audit.record(db, actor=actor, action={"role": "user.roles_reject", "onto": "kb.ontology_reject",
                                              "tpl": "template.candidate_reject"}[kind],
                     result="rejected", version=v.id, requested_by=v.requested_by)
    return v
