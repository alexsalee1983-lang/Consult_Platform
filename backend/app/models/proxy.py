"""六期 #1767（总成附录 F.7，迁移 0115）：代理期（请假代理）。每人至多一条：起止日 + 代理人（须同项目成员）。

规则只在 app/core/proxy.py：期间本人项目卡同时进代理人“我的任务”（只限两人同在的项目，签署卡不代）；
代理动作审计记“代理”；签署不可代理。
"""
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow


class ProxyPeriod(Base):
    __tablename__ = "proxy_periods"
    __table_args__ = (UniqueConstraint("user_id", name="uq_proxy_periods_user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))   # 请假的本人
    proxy_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)   # 代理人
    start_on: Mapped[date] = mapped_column(Date)
    end_on: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
