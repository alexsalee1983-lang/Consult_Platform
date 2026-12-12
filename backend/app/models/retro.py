from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow


class RetroAnswer(Base):
    """#1339（迁移 0096）：结项复盘三问与团队补充。question：diff 哪里和预期不一样 / keep 做得好下次保持 /
    next 下次怎么做（项目经理填）；team 团队成员各补一条。已过机密级检测；提交知识中心时再换项目代号、过一次检测。
    规则只在 app/project/retro.py；随项目删除。"""

    __tablename__ = "retro_answers"
    __table_args__ = (UniqueConstraint("project_id", "username", "question"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    username: Mapped[str] = mapped_column(String(64))
    question: Mapped[str] = mapped_column(String(8))
    text: Mapped[str] = mapped_column(String(500))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FollowupOpportunity(Base):
    """#1339（迁移 0096）：复盘 ⑤ 后续机会——只记机会名和规模，不带客户原文；项目经理确认后转商务（status=handed）。"""

    __tablename__ = "followup_opportunities"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    scale: Mapped[str] = mapped_column(String(50), default="")
    status: Mapped[str] = mapped_column(String(16), default="draft")     # draft 待确认 / handed 已转商务
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    handed_by: Mapped[str] = mapped_column(String(64), default="")
    handed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
