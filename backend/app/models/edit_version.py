from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow as _now


class EditVersion(Base):
    """条目级版本历史（#1780，迁移 0116；总成 v3.5 附录 F.4）：可编辑条目每改一次一行，version 即改后的 rev。

    obj_type note 速记（meeting_items）/ point 调研要点（research_points）；data 是该版可编辑字段的快照（项目区内容，
    不进审计）；source user 人 / agent / import 导入 / meeting 会议 / facts 事实确认表；note 如“恢复到第 2 版”。
    “恢复到此版”= 新建一版，不改历史。规则只在 app/project/edit_versions.py；删除项目时一并删除。
    """

    __tablename__ = "edit_versions"
    __table_args__ = (UniqueConstraint("obj_type", "obj_id", "version", name="uq_edit_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    obj_type: Mapped[str] = mapped_column(String(16))
    obj_id: Mapped[int] = mapped_column(Integer, index=True)
    version: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(16), default="user")
    actor: Mapped[str] = mapped_column(String(64), default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    note: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
