from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow


class MandayEntry(Base):
    """issue 1229 ③（迁移 0095）：人日——项目 × 人 × 周（周一）。estimated 由平台内记录现算后存档，
    confirmed 以本人确认数为准；不列 Agent 行。规则只在 app/project/plan_mandays.py。"""

    __tablename__ = "manday_entries"
    __table_args__ = (UniqueConstraint("project_id", "username", "week"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    username: Mapped[str] = mapped_column(String(64))
    week: Mapped[date] = mapped_column(Date)
    estimated: Mapped[float] = mapped_column(Float, default=0)
    confirmed: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PlanVersion(Base):
    """issue 1229 ③：调整计划 / 日程——每次保存版本 +1（无记录即 v1）。end_shift_days 结项推迟天数，
    超合同工期自动登记“时间”类变更（change_order_id）；summary 已过机密级检测。"""

    __tablename__ = "plan_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    summary: Mapped[str] = mapped_column(String(200))
    shift_days: Mapped[int] = mapped_column(Integer, default=0)
    end_shift_days: Mapped[int] = mapped_column(Integer, default=0)
    client_meeting: Mapped[bool] = mapped_column(Boolean, default=False)
    over_contract: Mapped[bool] = mapped_column(Boolean, default=False)
    change_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GateSignoff(Base):
    """issue 1229 ④：签署后要客户确认的交付件（D4、D5）的约定签回日期与拒签记录。due 为空时按签署日 +3 天；
    refused 拒签，route 分流 content 内容 / scope 范围 / time 时间；reason 已过机密级检测，不进审计。"""

    __tablename__ = "gate_signoffs"
    __table_args__ = (UniqueConstraint("project_id", "deliverable_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    deliverable_code: Mapped[str] = mapped_column(String(8))
    due: Mapped[date | None] = mapped_column(Date, nullable=True)
    refused: Mapped[bool] = mapped_column(Boolean, default=False)
    route: Mapped[str] = mapped_column(String(16), default="")
    reason: Mapped[str] = mapped_column(String(500), default="")
    change_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
