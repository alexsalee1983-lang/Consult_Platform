"""六期 B49：当下一问与萃取访谈（萃取四档 ②④，迁移 0086）。规则在 app/project/ask_now.py、app/project/interview.py。

ask_now_questions：顾问签署、结项复盘、或选择与 Agent 推荐不同时就地问的一句话问题。只存模板题面和模板选项，
不存项目代号、客户名和原文（主题是卡片类别、交付件代号或产品）；答案按“主题”汇进萃取问题（extraction_id），
由知识专家一键认可 / 改 / 不认。status：asked 待答 / answered 已答 / skipped 跳过。
extraction_interviews：萃取访谈，每月每产品最多一次。topic 是缺口键，outline 是 Agent 经网关备的提纲（过机密级检测），
transcript 是上传的转写稿（受访人确认前暂存，确认后投料并清空）。
status：scheduled 已预约 / transcribed 待受访人确认 / confirmed 已投料 / cancelled 取消。
"""
from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow


class AskNowQuestion(Base):
    __tablename__ = "ask_now_questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    trigger: Mapped[str] = mapped_column(String(16))
    product: Mapped[str] = mapped_column(String(16), default="")
    topic: Mapped[str] = mapped_column(String(64), default="")
    section: Mapped[str] = mapped_column(String(32), default="")
    question: Mapped[str] = mapped_column(String(200))
    options: Mapped[list] = mapped_column(JSON, default=list)
    choice: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="asked", index=True)
    extraction_id: Mapped[int | None] = mapped_column(ForeignKey("extraction_questions.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ExtractionInterview(Base):
    __tablename__ = "extraction_interviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    product: Mapped[str] = mapped_column(String(16), index=True)
    month: Mapped[str] = mapped_column(String(7), index=True)
    gap_id: Mapped[int | None] = mapped_column(Integer, nullable=True)   # 知识区缺口编号，不建外键（可能分库）
    topic: Mapped[str] = mapped_column(String(200))
    interviewee: Mapped[str] = mapped_column(String(64), index=True)
    expert: Mapped[str] = mapped_column(String(64), index=True)
    outline: Mapped[str] = mapped_column(Text, default="")
    outline_by: Mapped[str] = mapped_column(String(16), default="")      # agent / template
    scheduled_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    transcript: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="scheduled", index=True)
    upload_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
