from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow


class ConclusionDispute(Base):
    """结论异议（六期 #1149 D15，迁移 0096）：客户对差距项等结论有异议时登记，按三级处理。

    level 1 顾问与对接人 / 2 专家复核 / 3 交付总监；status open 处理中 / closed 已结案；
    outcome kept 保留差距项并列客户意见 / revised 已据补充证据修订。客户说法是项目区内容，不进审计。
    规则只在 app/project/disputes.py；删除项目时一并删除。"""

    __tablename__ = "conclusion_disputes"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    conclusion: Mapped[str] = mapped_column(String(200))
    client_view: Mapped[str] = mapped_column(Text, default="")
    level: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(8), default="open")
    outcome: Mapped[str] = mapped_column(String(8), default="")
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
