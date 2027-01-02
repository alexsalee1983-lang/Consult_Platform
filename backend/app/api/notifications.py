"""六期 A198（#1442）：通知中心与单一推送通道。

GET  /api/notifications       推送给本人的待办卡（最多 50 张）与未读数；口径见 app/project/notifications.py（业务角色、系统管理员）
POST /api/notifications/read  标为已读：给 keys 只标这些，不给标当前全部；返回未读数
GET  /api/events              推送通道（SSE，人人可连）：unread {unread, quiet} 未读数变了才发（quiet 为此刻是否勿扰，#1822）；changed {tables} 有表变了（只有表名）；
                              每 push_heartbeat_seconds 一次心跳并复核会话（只读不续期），连接最长 push_stream_seconds，到时浏览器自动重连。
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core import sessions
from ..core.auth import current_user
from ..core.config import get_settings
from ..core.db import SessionLocal, get_db
from ..core.permissions import BUSINESS_ROLES, SYS_ADMIN, require_any
from ..models import User
from ..project import notifications as nt
from ..services import push

router = APIRouter(tags=["notifications"])

RETRY_MS = 5000
UNREAD_ON = {push.TASKS, "users"}          # 待办表重算了、或个人设置（通知方式）改了，才重算未读数


class NoteOut(BaseModel):
    key: str
    kind: str
    title: str
    link: str
    project_code: str
    layer: str
    read: bool
    ts: float = 0.0          # 卡产生时间（秒），前端按 15 分钟窗口合并


class NotesOut(BaseModel):
    unread: int
    items: list[NoteOut]
    quiet: bool = False      # 附录 F.6（#1822）：勿扰中只累计计数、不弹提示条
    quiet_reason: str = ""   # duty 进行中场次的主问或记录人 / weekend 周末 / hours 个人时段
    week: dict[str, list] = {}   # #2620 近 7 天通知：days（MM-DD）/ action（要你动手）/ progress（推进），后端全量计数


class ReadIn(BaseModel):
    keys: list[str] | None = Field(default=None, max_length=nt.SEEN_CAP)


class UnreadOut(BaseModel):
    unread: int


_notify = [Depends(require_any(*BUSINESS_ROLES, SYS_ADMIN))]


@router.get("/api/notifications", response_model=NotesOut, dependencies=_notify)
def notifications(db: Session = Depends(get_db), user: User = Depends(current_user)) -> NotesOut:
    tasks, read, unread = nt.state(db, user)
    quiet, reason = nt.quiet_state(db, user)
    return NotesOut(unread=unread, quiet=quiet, quiet_reason=reason, week=nt.week7(tasks), items=[
        NoteOut(key=nt.key(t), kind=t.kind, title=t.title, link=t.link, project_code=t.project_code, layer=t.layer,
                read=nt.key(t) in read, ts=t.created_ts) for t in tasks[:nt.LIST_LIMIT]])


@router.post("/api/notifications/read", response_model=UnreadOut, dependencies=_notify)
def mark_read(body: ReadIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> UnreadOut:
    tasks = nt.pushed(db, user)
    nt.mark_read(user.id, [k[:80] for k in body.keys] if body.keys is not None else [nt.key(t) for t in tasks])
    read = set(nt.seen(user.id))
    return UnreadOut(unread=sum(nt.key(t) not in read for t in tasks))


def _unread(user_id: int) -> dict | None:
    """{unread, quiet}；None = 账号已停用或不在（结束推送）。quiet 随未读数一起推（附录 F.6），前端据此决定弹不弹。"""
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None or not user.is_active:
            return None
        return {"unread": nt.unread(db, user), "quiet": nt.quiet_state(db, user)[0]}


def _alive(token: str, user_id: int) -> bool:
    data = sessions.load(token, touch=False)
    return data is not None and data.user_id == user_id


def _ev(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.get("/api/events")
async def events(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> StreamingResponse:
    uid, token = user.id, request.cookies.get(sessions.COOKIE_NAME) or ""
    db.close()                         # 长连接不占数据库连接：鉴权读完即还
    st = get_settings()

    async def gen() -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        h = push.hub()
        q = h.subscribe()
        try:
            yield f"retry: {RETRY_MS}\n\n"
            last = await asyncio.to_thread(_unread, uid)
            if last is None:
                return
            yield _ev("unread", last)
            end = loop.time() + st.push_stream_seconds
            while (left := end - loop.time()) > 0:
                try:
                    changed = await asyncio.wait_for(q.get(), timeout=min(left, st.push_heartbeat_seconds))
                except TimeoutError:
                    if loop.time() >= end or not await asyncio.to_thread(_alive, token, uid):
                        return
                    yield ": ping\n\n"
                    continue
                while not q.empty():               # 紧接着的几批合成一条
                    changed |= q.get_nowait()
                if changed & UNREAD_ON:
                    n = await asyncio.to_thread(_unread, uid)
                    if n is None:
                        return
                    if n["unread"] != last["unread"]:
                        last = n
                        yield _ev("unread", n)
                yield _ev("changed", {"tables": sorted(changed)})
        finally:
            h.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
