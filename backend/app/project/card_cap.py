"""卡片上限与抽检（五期 A67，docs/交付链人机分工与页面.md 第七节 5）。不建表，迁移 0067 只给 confirmations 加 spot_check。

1. 上限：Agent 发卡（confirmations.create）关联了交付件、该交付件已有 card_cap 张待处理卡时，新卡若“可自动处理”
   （CAPPABLE 类型、有推荐、Agent 发的），平台按推荐自动处理（resolved_by=platform），Agent 照推荐继续；
   按比例（card_spot_rate，按该类状态自适应）抽中的记 spot_check=pending，进抽检队列。
   影响大的先出：交付链一步发多张卡时卡门禁的类型排在前（runs.by_impact）；必须人来的（入库确认、知识不足、
   发现表确认、客户批注、定制项、平台卡）不在 CAPPABLE 里，永远照常出，也占上限名额。
2. 抽检：通过保持；不通过退回人工（卡重新打开，清掉自动选择），spot_check=failed。
3. 推翻率高自动恢复为每次都出：该类最近的抽检结论按 automation_ledger.spot_state（与事实自动确认同一规则）判，
   最近一次不通过后连续通过不到 RECOVER 条为 tight，这一类每张都照常出；照常出的卡记 pending，人处理后
   选了推荐记 passed、否则 failed，攒够连续通过自动恢复。
审计：confirmation.auto_resolve（自动，进 F5 自动化账本）、confirmation.spot_check，只记编号、类型、交付件，不记原文。
"""
from __future__ import annotations

import random
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.db import utcnow
from ..models import Confirmation, Project, User
from ..services import automation_ledger
from . import card_model

CAPPABLE = frozenset({"方案取舍", "来源冲突", "证据不足", "范围确认"})
AUTO_BY = card_model.AUTO_BY
PENDING, PASSED, FAILED = "pending", "passed", "failed"


class CardCapError(ValueError):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def cappable(kind: str) -> bool:
    return kind in CAPPABLE


def state(db: Session, kind: str) -> dict[str, Any]:
    """该类卡（全平台）最近的抽检结论决定：tight 每张都出；否则给自动处理后的抽检比例。"""
    rows = db.scalars(select(Confirmation.spot_check).where(
        Confirmation.kind == kind, Confirmation.spot_check.in_((PASSED, FAILED)))
        .order_by(Confirmation.id.desc()).limit(automation_ledger.RELAX)).all()
    return automation_ledger.spot_state([r == PASSED for r in reversed(rows)], get_settings().card_spot_rate)


def on_created(db: Session, c: Confirmation) -> None:
    """发卡后调用（已 flush，未提交）：超上限的按推荐自动处理并按比例抽检；推翻率高的类照常出并记待抽检。"""
    if not (c.deliverable_code and c.recommendation and c.agent_code and cappable(c.kind)):
        return
    st = state(db, c.kind)
    if st["state"] == "tight":
        c.spot_check = PENDING
        return
    shown = db.scalar(select(func.count(Confirmation.id)).where(
        Confirmation.project_id == c.project_id, Confirmation.deliverable_code == c.deliverable_code,
        Confirmation.status == "open", Confirmation.id != c.id)) or 0
    if shown < get_settings().card_cap:
        return
    sampled = random.random() < st["rate"]
    text = next((o["text"] for o in c.options or [] if o.get("key") == c.recommendation), "")
    c.status, c.choice = "resolved", c.recommendation
    c.resolution = f"平台按推荐自动处理（本交付件待处理卡已达上限）：选 {c.recommendation}：{text}"
    c.resolved_by, c.resolved_at = AUTO_BY, utcnow()
    c.spot_check = PENDING if sampled else ""
    audit.record(db, actor=AUTO_BY, action="confirmation.auto_resolve", result="allowed",
                 project_code=c.project.code, confirmation_id=c.id, kind=c.kind, deliverable=c.deliverable_code,
                 sampled=sampled)


def on_resolved(c: Confirmation) -> None:
    """人处理了一张照常出、待抽检的卡（推翻率高的类）：选了推荐算通过，否则算推翻。"""
    if c.spot_check == PENDING and c.resolved_by != AUTO_BY:
        c.spot_check = PASSED if c.choice and c.choice == c.recommendation else FAILED


def queue(db: Session, project: Project) -> list[Confirmation]:
    return list(db.scalars(select(Confirmation).where(
        Confirmation.project_id == project.id, Confirmation.status == "resolved",
        Confirmation.resolved_by == AUTO_BY, Confirmation.spot_check == PENDING).order_by(Confirmation.id)))


def verdict(db: Session, user: User, project: Project, c: Confirmation, passed: bool) -> Confirmation:
    """抽检结论：通过保持自动处理；不通过退回人工（卡重新打开）。"""
    if c.project_id != project.id or c.resolved_by != AUTO_BY or c.spot_check != PENDING or c.status != "resolved":
        raise CardCapError(422, "只有待抽检的自动处理卡能下抽检结论")
    c.spot_check = PASSED if passed else FAILED
    if not passed:
        c.status, c.choice, c.resolution, c.resolved_by, c.resolved_at = "open", "", "", "", None
    audit.record(db, actor=user.username, action="confirmation.spot_check", result="ok" if passed else "failed",
                 project_code=project.code, confirmation_id=c.id, kind=c.kind, deliverable=c.deliverable_code)
    db.commit()
    db.refresh(c)
    return c
