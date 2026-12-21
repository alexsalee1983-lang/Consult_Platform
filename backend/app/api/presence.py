"""六期 #1859（总成附录 F.4）：多人编辑“正在编辑”在线状态接口。

POST 登记 / 续期、DELETE 释放、GET 列表；规则只在 app/project/presence.py。
权限同项目可见性：业务角色可用，非项目成员 404。只返回显示名与时间，不含正文；不记审计、不阻止保存。
"""
import re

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
    kind: str = Field(max_length=32)
    obj: str = Field(max_length=64)
    section: str = Field(max_length=64)


def _check(kind: str, obj: str, section: str = "s") -> None:
    """键格式在成员检查之后再校验：非成员一律先得 404，不因 422 暴露接口细节（#1723 渗透用例）。"""
    for val, pat in ((kind, svc.KIND_RE), (obj, svc.OBJ_RE), (section, svc.SECTION_RE)):
        if not re.fullmatch(pat, val):
            raise HTTPException(422, "对象类型、对象编号或段落键格式不对")


@router.get("/{code}/presence")
def list_presence(code: str, kind: str = Query(max_length=32), obj: str = Query(max_length=64),
                  db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    _check(kind, obj)
    return {"ttl_seconds": svc.TTL_SECONDS, "items": svc.listing(p.code, kind, obj, user_id=user.id)}


@router.post("/{code}/presence")
def touch_presence(code: str, body: PresenceIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    _check(body.kind, body.obj, body.section)
    try:
        svc.touch(p.code, body.kind, body.obj, body.section, user_id=user.id, name=user.display_name or user.username)
    except svc.Full:
        raise HTTPException(429, "正在编辑登记已满，稍后再试") from None
    return {"ok": True, "ttl_seconds": svc.TTL_SECONDS}


@router.delete("/{code}/presence")
def release_presence(code: str, kind: str = Query(max_length=32), obj: str = Query(max_length=64),
                     section: str = Query(max_length=64),
                     db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    _check(kind, obj, section)
    return {"ok": svc.release(p.code, kind, obj, section, user_id=user.id)}
