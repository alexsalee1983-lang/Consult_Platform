"""六期 #1767（总成附录 F.7）：代理期（请假代理）规则，唯一一处。

- 本人在账户区设代理期（起止日 + 代理人）；代理人须与本人同在至少一个在办项目（否则 422），不能是本人。
- 期间本人的项目卡同时出现在代理人“我的任务”（只限两人同在的项目；签署卡不代），标“代 〈某人〉”。
- 代理人从代理卡去办事时，前端带请求头 X-Proxy-For: 〈本人用户名〉；audit.record() 核对代理期有效（且双方都是
  该项目成员）后在审计 detail 里记 proxy=“代理”、on_behalf_of=本人；无效的声明不记，权限照代理人自己的算。
- 签署不可代理：签署接口见到该请求头一律 403（签署人请假由项目经理在团队表换签署人，5.9 转交）。
"""
from __future__ import annotations

from datetime import date

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from . import clock
from ..models import Project, ProjectMember, ProxyPeriod, User
from .errors import ServiceError
from . import audit
from .auth import current_user
from .db import get_db

HEADER = "X-Proxy-For"
LABEL = "代理"
MAX_DAYS = 90                                          # 一次代理期最长 90 天（v3.5 默认）


class ProxyError(ServiceError):
    pass


def shared(db: Session, a: int, b: int) -> dict[int, str]:
    """两人同在的在办项目：{项目编号: 代号}。"""
    m1, m2 = aliased(ProjectMember), aliased(ProjectMember)
    rows = db.execute(select(Project.id, Project.code).join(m1, m1.project_id == Project.id)
                      .join(m2, m2.project_id == Project.id)
                      .where(m1.user_id == a, m2.user_id == b, Project.deleted_at.is_(None)))
    return {pid: code for pid, code in rows}


def candidates(db: Session, user: User) -> list[User]:
    """可设为代理人的人：与本人同在任一在办项目的其他在用账号。"""
    mine = select(ProjectMember.project_id).join(Project, Project.id == ProjectMember.project_id) \
        .where(ProjectMember.user_id == user.id, Project.deleted_at.is_(None))
    return list(db.scalars(select(User).join(ProjectMember, ProjectMember.user_id == User.id)
                           .where(ProjectMember.project_id.in_(mine), User.id != user.id, User.is_active.is_(True))
                           .distinct().order_by(User.username)))


def mine(db: Session, user: User) -> ProxyPeriod | None:
    return db.scalar(select(ProxyPeriod).where(ProxyPeriod.user_id == user.id))


def covering(db: Session, user: User, today: date | None = None) -> list[tuple[ProxyPeriod, User]]:
    """今天由本人代理的人（代理期生效中）。"""
    today = today or clock.today()
    return [(p, u) for p, u in db.execute(
        select(ProxyPeriod, User).join(User, User.id == ProxyPeriod.user_id)
        .where(ProxyPeriod.proxy_id == user.id, ProxyPeriod.start_on <= today, ProxyPeriod.end_on >= today,
               User.is_active.is_(True)).order_by(User.username)).tuples()]


def set_period(db: Session, user: User, proxy: str, start: date, end: date) -> ProxyPeriod:
    if end < start:
        raise ProxyError(422, "结束日不能早于开始日")
    if end < clock.today():
        raise ProxyError(422, "结束日已过")
    if (end - start).days > MAX_DAYS:
        raise ProxyError(422, f"代理期最长 {MAX_DAYS} 天")
    who = db.scalar(select(User).where(User.username == proxy, User.is_active.is_(True)))
    if who is None or who.id == user.id or not shared(db, user.id, who.id):
        raise ProxyError(422, "代理人须为同项目成员（且不能是本人）")
    row = mine(db, user) or ProxyPeriod(user_id=user.id)
    row.proxy_id, row.start_on, row.end_on = who.id, start, end
    db.add(row)
    db.commit()
    audit.record(db, actor=user.username, action="proxy_period_set", result="allowed",
                 proxy=who.username, start=start.isoformat(), end=end.isoformat())
    return row


def clear(db: Session, user: User) -> bool:
    row = mine(db, user)
    if row is None:
        return False
    db.delete(row)
    db.commit()
    audit.record(db, actor=user.username, action="proxy_period_clear", result="allowed")
    return True


def acting_for(db: Session, actor: str, principal: str, project_code: str = "") -> bool:
    """actor 此刻是否确在代 principal 办事（代理期生效；有项目时双方都须是该项目成员）。"""
    if not principal or principal == actor:
        return False
    ids = dict(db.execute(select(User.username, User.id).where(User.username.in_((actor, principal)))).tuples().all())
    if len(ids) < 2:
        return False
    today = clock.today()
    ok = db.scalar(select(ProxyPeriod.id).where(ProxyPeriod.user_id == ids[principal], ProxyPeriod.proxy_id == ids[actor],
                                                ProxyPeriod.start_on <= today, ProxyPeriod.end_on >= today))
    if ok is None:
        return False
    return not project_code or project_code in shared(db, ids[actor], ids[principal]).values()


def no_proxy_sign(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> None:
    """签署步依赖：带代理声明的请求一律 403，并记审计。"""
    if request.headers.get(HEADER, "").strip():
        audit.record(db, actor=user.username, action="proxy_denied", result="blocked", step="sign",
                     path=request.url.path[:200])
        raise HTTPException(403, "签署不可代理：签署人请假时由项目经理在团队表换签署人")
