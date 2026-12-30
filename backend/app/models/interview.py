from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow


class InterviewSchedule(Base):
    """访谈日程（六期 A106，迁移 0084）：一个项目一份。auto 是最近一次自动排的结果（B73 候选的基线），
    sessions 是顾问拖动后保存的版本；status draft 草稿 / sent 已发客户接口人确认 / confirmed 客户已确认并回填主计划。
    姓名、角色是项目区内容，不进审计。规则只在 app/project/interview_plan.py。"""

    __tablename__ = "interview_schedules"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), unique=True, index=True)
    auto: Mapped[list] = mapped_column(JSON, default=list)
    sessions: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    rev: Mapped[int] = mapped_column(Integer, default=0, server_default="0")   # A199：保存修订号，每次保存加 1
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_by: Mapped[str] = mapped_column(String(64), default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # issue 2433（迁移 0119）：最近一次下载给客户确认时的 {"rev", "sessions"} 快照，供改期通知；没导出过为 null
    exported: Mapped[dict | None] = mapped_column(JSON, nullable=True)
