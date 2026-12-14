"""驾驶舱首屏聚合（六期 A183 续，issue 1462）：GET /api/projects/{code}/cockpit 一次取齐首屏各段。

各段直接复用原接口的处理函数，内容与单独取完全一致；某段出错只在 errors 里记 {status, detail}，
其余段照常返回，前端按卡片提示“没取到，重试”并改取该段原接口（保留 A157 口径）。
权限同项目可见性：业务角色可用，非项目成员 404。
"""
import logging
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from . import consultant_aids, customizations, deliverables, panorama, pm_line, projects, requirements

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/projects", tags=["cockpit"], dependencies=[Depends(require_business)])

Part = Callable[[str, Session, User], Any]
# 段名 → 原接口处理函数（前端 api.js 的 COCKPIT_PARTS 与此同表，各段写进通用共用表）
PARTS: dict[str, Part] = {
    "project": projects.get_project,
    "members": projects.list_members,
    "pm": pm_line.pm_overview,
    "health": pm_line.project_health,
    "panorama": lambda c, db, u: panorama.get_panorama(c, False, db, u),
    "customizations": customizations.list_customizations,
    "analysis_desk": consultant_aids.analysis_desk_view,
    "change_orders": requirements.change_orders,
    "revision_instructions": requirements.revision_instructions,
    "kb_line": deliverables.kb_line,
    "kb_precheck": deliverables.kb_precheck_view,
    "gap_judgement": lambda c, db, u: consultant_aids.gap_judgement_view(c, True, db, u),
    "key_persons": projects.list_key_persons,
}


@router.get("/{code}/cockpit")
def cockpit(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    project_for_member(db, code, user)   # 非成员整体 404，不逐段报错
    sections: dict[str, Any] = {}
    errors: dict[str, dict] = {}
    for name, fn in PARTS.items():
        try:
            sections[name] = jsonable_encoder(fn(code, db, user))
        except HTTPException as e:
            db.rollback()
            errors[name] = {"status": e.status_code, "detail": e.detail}
        except Exception as e:   # 一段出错不拖垮整个首屏，按 500 交前端改取原接口；日志只记段名与异常类型
            db.rollback()
            log.warning("驾驶舱聚合 %s 段出错：%s", name, type(e).__name__)
            errors[name] = {"status": 500, "detail": "这部分没取到"}
    return {"sections": sections, "errors": errors}
