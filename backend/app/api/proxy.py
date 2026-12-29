"""六期 #1767（总成附录 F.7）：账户区“代理期”（请假代理）。规则只在 app/core/proxy.py。

GET    /api/me/proxy   本人的代理期、今天由本人代理的人、可选代理人（同项目成员）
PUT    /api/me/proxy   设或改代理期（起止日 + 代理人，须同项目成员，否则 422）
DELETE /api/me/proxy   取消代理期
只给业务角色（系统管理员、安全审计员不进项目，403）。
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core import clock
from ..core import proxy
from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import require_business
from ..models import User

router = APIRouter(prefix="/api/me/proxy", tags=["proxy"], dependencies=[Depends(require_business)])


class ProxyIn(BaseModel):
    proxy: str = Field(min_length=1, max_length=64)
    start: date
    end: date


class PeriodOut(BaseModel):
    proxy: str
    proxy_name: str
    start: date
    end: date
    active: bool


class PersonOut(BaseModel):
    user: str
    name: str
    start: date | None = None
    end: date | None = None


class ProxyOut(BaseModel):
    mine: PeriodOut | None
    covering: list[PersonOut]
    candidates: list[PersonOut]


def _out(db: Session, user: User) -> ProxyOut:
    row, today = proxy.mine(db, user), clock.today()
    mine = None
    if row is not None:
        who = db.get(User, row.proxy_id)
        mine = PeriodOut(proxy=who.username if who else "", proxy_name=(who.display_name or who.username) if who else "",
                         start=row.start_on, end=row.end_on, active=row.start_on <= today <= row.end_on)
    return ProxyOut(mine=mine,
                    covering=[PersonOut(user=u.username, name=u.display_name or u.username, start=p.start_on, end=p.end_on)
                              for p, u in proxy.covering(db, user, today)],
                    candidates=[PersonOut(user=u.username, name=u.display_name or u.username)
                                for u in proxy.candidates(db, user)])


@router.get("", response_model=ProxyOut)
def get_proxy(db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProxyOut:
    return _out(db, user)


@router.put("", response_model=ProxyOut)
def put_proxy(body: ProxyIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProxyOut:
    try:
        proxy.set_period(db, user, body.proxy, body.start, body.end)
    except proxy.ProxyError as e:
        raise HTTPException(e.status, e.detail) from e
    return _out(db, user)


@router.delete("", response_model=ProxyOut)
def delete_proxy(db: Session = Depends(get_db), user: User = Depends(current_user)) -> ProxyOut:
    proxy.clear(db, user)
    return _out(db, user)
