"""客户要求与安全事件通知台账接口（#1237 G2）。规则在 app/project/client_requests.py。

GET  /api/projects/{code}/client-requests                    台账（项目成员；非成员 404）
POST /api/projects/{code}/client-requests                    登记客户书面要求或安全事件（项目经理）
POST /api/projects/{code}/client-requests/{id}/done          登记落实 / 已通知客户（项目经理）
POST /api/projects/{code}/tier                               改为严格保护（项目经理，写客户通知文号，即时生效）
GET  /api/projects/{code}/access-summary[?since=&until=&format=csv]
                                                             本项目访问记录摘要（项目经理）：日期 × 账号 × 操作 计数，不含原文
"""
from __future__ import annotations

from datetime import date, datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import project_for_member, require_business
from ..models import User
from ..project import client_requests as svc

router = APIRouter(prefix="/api/projects", tags=["client-requests"], dependencies=[Depends(require_business)])


class RequestIn(BaseModel):
    kind: str = Field(max_length=16)
    ref: str = Field(max_length=200)            # 长度在服务层校验（64），先让非成员拿到 404
    received_at: datetime


class DoneIn(BaseModel):
    done_ref: str = Field(max_length=200)


class TierIn(BaseModel):
    tier: str = Field(pattern="^strict$")
    ref: str = Field(max_length=200)


def _err(e: svc.RequestError) -> HTTPException:
    return HTTPException(e.status, e.detail)


@router.get("/{code}/client-requests")
def listing(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return svc.listing(db, user, p)


@router.post("/{code}/client-requests", status_code=201)
def register(code: str, body: RequestIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        r = svc.register(db, user, p, body.kind, body.ref, body.received_at)
    except svc.RequestError as e:
        raise _err(e) from None
    return svc.View(r, svc.aware(r.created_at)).out()


@router.post("/{code}/client-requests/{rid}/done")
def complete(code: str, rid: int, body: DoneIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        r = svc.complete(db, user, p, rid, body.done_ref)
    except svc.RequestError as e:
        raise _err(e) from None
    return svc.View(r, svc.aware(r.done_at or r.created_at)).out()


@router.post("/{code}/tier")
def change_tier(code: str, body: TierIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return svc.change_tier(db, user, p, body.ref)
    except svc.RequestError as e:
        raise _err(e) from None


@router.get("/{code}/access-summary", response_model=None)
def access_summary(code: str, since: date | None = None, until: date | None = None,
                   fmt: str = Query("json", alias="format", pattern="^(json|csv)$"),
                   db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict | Response:
    p = project_for_member(db, code, user)
    try:
        if fmt == "csv":
            body = svc.access_csv(db, user, p, since, until)
            return Response(body, media_type="text/csv; charset=utf-8", headers={
                "Content-Disposition": f'attachment; filename="access-summary.csv"; '
                                       f"filename*=UTF-8''{quote(p.code + '-访问记录摘要.csv')}", "Cache-Control": "no-store"})
        return {"code": p.code, "rows": svc.access_summary(db, user, p, since, until)}
    except svc.RequestError as e:
        raise _err(e) from None
