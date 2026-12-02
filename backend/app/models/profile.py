from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow as _now


class ProjectProfileValue(Base):
    """项目画像与“只有你知道的”（五期 A56，迁移 0067）：一项一行，字段由产品配置 inputs.ask 声明。

    规则只在 app/project/profile.py：值过机密级检测才保存；审计只记字段名与长度，不记值。删除项目时一并删除。
    """

    __tablename__ = "project_profile_values"
    __table_args__ = (UniqueConstraint("project_id", "key", name="uq_project_profile_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    key: Mapped[str] = mapped_column(String(40))
    value: Mapped[str] = mapped_column(Text)
    updated_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
