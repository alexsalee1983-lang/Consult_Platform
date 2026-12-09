"""六期 F1（issue #960）：对象上“当前用户可执行操作”。

约定：可被操作的对象（变更单、会议回流、确认卡、删除申请、先行启动、关口合签、项目设置）在详情 / 列表接口里
带 allowed_actions（动作名列表）和 blocked_reason（不能做时给人看的中文原因，能做或不适用时为空）。
每个模块写一个“为什么不能做”的函数（返回原因或 None），接口校验和这里的计算调用同一个函数，不另写一套；
对象状态不允许的动作（如已生效的变更单不能再确认）不进 allowed_actions，也不给原因。
非成员仍由 project_for_member 返回 404，allowed_actions 只在能看到对象之后才算，不泄露对象是否存在。
"""
from __future__ import annotations

from collections.abc import Mapping

from sqlalchemy.orm import Session

from ..models import Project, User
from .permissions import PROJECT_MANAGER, membership


def pack(checks: Mapping[str, str | None]) -> dict:
    """checks：当前状态下适用的动作 → 不能做的原因（None 表示能做）。"""
    return {"allowed_actions": [a for a, why in checks.items() if why is None],
            "blocked_reason": next((why for why in checks.values() if why), "")}


def not_manager(db: Session, project: Project, user: User, reason: str) -> str | None:
    """不是本项目项目经理时返回 reason。"""
    m = membership(db, project.id, user.id)
    return None if m is not None and m.project_role == PROJECT_MANAGER else reason
