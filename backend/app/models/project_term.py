from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow as _now


class ProjectTerm(Base):
    """项目术语表与关键数字表（五期 A62，迁移 0074）：一行一个术语（部门、系统、简称）或关键数字（人数、金额、时限）。

    规则只在 app/project/consistency.py：从 D1、D3 当前正文按程序规则自动建（可重复执行，整表重算），
    交付链起草时交给 Agent 统一用语和数字，签署前比对 D4～D8 不一致出“一致性核对”卡。
    自动生成，不给人工编辑入口；删除项目时一并删除。
    """
    __tablename__ = "project_terms"
    __table_args__ = (UniqueConstraint("project_id", "kind", "name", name="uq_project_term"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(8))              # term 术语 / number 关键数字
    # 六期 A223：同表另存项目口径 opinion 客户意见 / avoid 敏感措辞（手工或会议回流，规则在 voice.py，整表重算不动）
    category: Mapped[str] = mapped_column(String(8))          # 部门 / 系统 / 简称；人数 / 金额 / 时限 / 数量
    name: Mapped[str] = mapped_column(String(64))             # 术语名或数字的说法（如“SOC 值班人员”）
    value: Mapped[str] = mapped_column(String(64), default="")   # 关键数字的值（如“6人”）；简称的全称
    source: Mapped[str] = mapped_column(String(8))            # D1 / D3
    section_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
