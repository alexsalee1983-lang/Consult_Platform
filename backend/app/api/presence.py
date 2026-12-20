"""六期 #1859（总成附录 F.4）：多人编辑“正在编辑”在线状态接口。

POST 登记 / 续期、DELETE 释放、GET 列表；规则只在 app/project/presence.py。
权限同项目可见性：业务角色可用，非项目成员 404。只返回显示名与时间，不含正文；不记审计、不阻止保存。
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import presence as svc

router = APIRouter(prefix="/api/projects", tags=["presence"], dependencies=[Depends(require_business)])


class PresenceIn(BaseModel):
    kind: str = Field(pattern=svc.KIND_RE)
    obj: str = Field(pattern=svc.OBJ_RE)
    section: str = Field(pattern=svc.SECTION_RE)


@router.get("/{code}/presence")
def list_presence(code: str, kind: str = Query(pattern=svc.KIND_RE), obj: str = Query(pattern=svc.OBJ_RE),
                  db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {"ttl_seconds": svc.TTL_SECONDS, "items": svc.listing(p.code, kind, obj, user_id=user.id)}


@router.post("/{code}/presence")
def touch_presence(code: str, body: PresenceIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        svc.touch(p.code, body.kind, body.obj, body.section, user_id=user.id, name=user.display_name or user.username)
    except svc.Full:
        raise HTTPException(429, "正在编辑登记已满，稍后再试") from None
    return {"ok": True, "ttl_seconds": svc.TTL_SECONDS}


@router.delete("/{code}/presence")
def release_presence(code: str, kind: str = Query(pattern=svc.KIND_RE), obj: str = Query(pattern=svc.OBJ_RE),
                     section: str = Query(pattern=svc.SECTION_RE),
                     db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {"ok": svc.release(p.code, kind, obj, section, user_id=user.id)}
