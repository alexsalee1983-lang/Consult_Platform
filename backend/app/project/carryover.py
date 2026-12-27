"""承接上一期项目（#1299，依据 #1240 负责人 12-12“全部按建议”、统筹 12-26 转达“入口按默认”）。

- 入口：立项时选上一期项目（predecessor）。立项人须是上一期项目成员（不是成员与不存在一样，不暴露项目是否存在），
  上一期项目未删除；代号记进立项快照（立项后不变，项目删除时快照保留），不加表结构。
- 只承接去标识结论，不承接原文：只取上一期严格保护项目仍有效（未撤下、同意未撤回）的摘要卡，
  每张再过一遍 deid_check（kb/deid_check.py），结论为“通过”的才承接评估项、现状、数量级；
  “有条件通过”“退回”的只计数。不承接现场证据编号、签字单编号、同意文号、上传人。
- 标准保护项目没有摘要卡（资料是原文），不承接；上一期项目已删除时摘要卡已清空，不承接。
- 新项目成员可看（非成员 404）；读取时还须是上一期项目成员，否则只给条数与说明（issue 2280）。
- 审计只在立项承接时记一次（issue 2280），只记上一期代号与张数，不记卡片内容。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import membership
from ..kb import deid_check
from ..models import Project, User
from ..models.consent import SummaryCard

NOTE_STANDARD = "上一期为标准保护项目，资料是原文，不承接；只有严格保护项目的去标识摘要卡结论可承接"
NOTE_DELETED = "上一期项目已删除，摘要卡已清空，不承接"
NOTE_NOT_MEMBER = "你现在不是上一期项目 {code} 的成员，可承接结论 {n} 条，内容不显示；需要时请上一期项目经理加你为成员"
NOTE_OK = "只承接上一期去标识摘要卡里经去标识检查“通过”的结论；现场证据编号与原文留在上一期，需要时重新核实"


def resolve(db: Session, user: User, code: str) -> str:
    """立项时核对上一期项目，返回规范代号；空串表示不承接。不合格抛 ValueError（文案可直接给界面）。"""
    code = (code or "").strip().upper()
    if not code:
        return ""
    p = db.scalar(select(Project).where(Project.code == code))
    if p is None or membership(db, p.id, user.id) is None:
        raise ValueError(f"上一期项目 {code} 不存在或你不是它的成员")
    if p.deleted_at is not None:
        raise ValueError(f"上一期项目 {code} 已删除，不能承接")
    return code


def _collect(db: Session, prev: Project | None) -> tuple[list[dict[str, Any]], int, str]:
    """上一期可承接的卡、去标识未通过的张数、说明。"""
    if prev is None or prev.deleted_at is not None:
        return [], 0, NOTE_DELETED
    if prev.tier != "strict":
        return [], 0, NOTE_STANDARD
    cards: list[dict[str, Any]] = []
    skipped = 0
    rows = db.scalars(select(SummaryCard).where(SummaryCard.project_id == prev.id,
                                                SummaryCard.withdrawn.is_(False)).order_by(SummaryCard.seq))
    for c in rows:
        verdict = deid_check.check("\n".join((c.item, c.finding, c.magnitude))).conclusion
        if verdict != "通过":
            skipped += 1
            continue
        cards.append({"item": c.item, "finding": c.finding, "magnitude": c.magnitude, "deid": verdict})
    return cards, skipped, NOTE_OK


def record_at_create(db: Session, actor: str, project: Project, code: str) -> None:
    """issue 2280：承接审计只在立项承接时记一次（读取不再记），只记上一期代号与张数。"""
    cards, skipped, _ = _collect(db, db.scalar(select(Project).where(Project.code == code)))
    audit.record(db, actor=actor, action="project.carryover", result="allowed", project_code=project.code,
                 predecessor=code, carried=len(cards), skipped=skipped)


def view(db: Session, user: User, project: Project) -> dict[str, Any]:
    from . import configs        # 延迟导入：configs 在立项时调用本模块

    snap = configs.snapshot(db, project) if configs._row(db, project) is not None else {}
    code = str(snap.get("predecessor") or "")
    out: dict[str, Any] = {"predecessor": code, "cards": [], "skipped": 0, "withheld": 0, "note": ""}
    if not code:
        return out
    prev = db.scalar(select(Project).where(Project.code == code))
    cards, skipped, note = _collect(db, prev)
    if cards and (prev is None or membership(db, prev.id, user.id) is None):
        # issue 2280：读取时再核对上一期成员资格（立项后退出上一期、或新项目其他成员不是上一期成员），只给计数与说明
        out["withheld"] = len(cards)
        out["note"] = NOTE_NOT_MEMBER.format(code=code, n=len(cards))
        return out
    out.update(cards=cards, skipped=skipped, note=note)
    return out
