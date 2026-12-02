from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow


class ChangeOrder(Base):
    """变更单（五期 A73，迁移 0077）：合同外需求由四期 A40 纪要回填 / 会上勾选起草，落库等项目经理确认。

    status：draft 待项目经理确认 / agreement 已确认、待补充协议 / effective 已转定制项 / rejected 未通过。
    涉及费用或合同条款的（commercial）确认后先到 agreement，补充协议签后才转定制项（customization_id）。
    request、comment 是项目区内容，不进审计。规则只在 app/project/requirements.py。
    """

    __tablename__ = "change_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    request: Mapped[str] = mapped_column(Text)
    affects: Mapped[list] = mapped_column(JSON, default=list)          # 影响的交付件代号
    weeks: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 估计增加的工期周数
    commercial: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(16))                    # 会上勾选 / 会议纪要
    status: Mapped[str] = mapped_column(String(16), default="draft")
    comment: Mapped[str] = mapped_column(Text, default="")             # 项目经理意见（已过机密级检测）
    customization_id: Mapped[int | None] = mapped_column(ForeignKey("customizations.id"), nullable=True)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_by: Mapped[str] = mapped_column(String(64), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
