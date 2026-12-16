from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow as _now


class ProjectFact(Base):
    """六期 工序 v2 5.1 项目全景（迁移 0107）：一行一个字段，字段级修订号 + 来源。

    字段清单在 products/facts/catalog.yaml（产品 × 9 维度）；规则只在 app/project/facts.py。
    值过机密级检测才保存；停用不删除（S5，active=False）；属客户数据，随项目删除、受保留期约束。
    """

    __tablename__ = "project_facts"
    __table_args__ = (UniqueConstraint("project_id", "key", name="uq_project_fact_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    dimension: Mapped[str] = mapped_column(String(20))
    key: Mapped[str] = mapped_column(String(60))
    value: Mapped[str] = mapped_column(JSON, default="")
    status: Mapped[str] = mapped_column(String(16))          # 见 app/project/facts.STATUSES
    source_type: Mapped[str] = mapped_column(String(16), default="consultant")
    source_ref: Mapped[str] = mapped_column(String(200), default="")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ProjectFactRevision(Base):
    """项目全景修订表：每次改值一行（旧值哈希、新值、来源、操作人）。属客户数据：随项目删除；审计只记哈希。"""

    __tablename__ = "project_fact_revisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    key: Mapped[str] = mapped_column(String(60))
    revision: Mapped[int] = mapped_column(Integer)
    old_hash: Mapped[str] = mapped_column(String(64), default="")
    value: Mapped[str] = mapped_column(JSON, default="")
    status: Mapped[str] = mapped_column(String(16))
    source_type: Mapped[str] = mapped_column(String(16))
    source_ref: Mapped[str] = mapped_column(String(200), default="")
    actor: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
