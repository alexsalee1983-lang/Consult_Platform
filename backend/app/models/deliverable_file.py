from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow as _now


class DeliverableFile(Base):
    """多文件交付件的“本次文件清单”（五期 A61，迁移 0073）：一行一份文件（如 D6 的一份制度）。

    规则只在 app/project/multifile.py：按产品配置的文件基线与触发条件预填；增减记结构类定制项（source=files），
    项目经理确认后生效；纳入的文件逐份起草成该交付件的一章（section_seq）。只有配置与状态，不存正文；
    title 是基线文件名或经机密级检测的定制文件名。删除项目时一并删除。
    """

    __tablename__ = "deliverable_files"
    __table_args__ = (UniqueConstraint("project_id", "deliverable_code", "file_key", name="uq_deliverable_file"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    deliverable_code: Mapped[str] = mapped_column(String(8))
    component_id: Mapped[str] = mapped_column(String(16))           # 产品配置 outputs 里 per: document 的组件
    file_key: Mapped[str] = mapped_column(String(32))               # 基线编号；定制文件为 X-<定制项编号>
    position: Mapped[int] = mapped_column(Integer, default=0)
    tier: Mapped[str] = mapped_column(String(16), default="")       # 方针 / 办法 / 规程 / 细则 / 说明 …
    title: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(8))                  # 新建 / 修订 / 保留
    included: Mapped[bool] = mapped_column(Boolean, default=True)
    reason: Mapped[str] = mapped_column(String(200), default="")    # 出或不出的平台说明（不含客户原文）
    origin: Mapped[str] = mapped_column(String(16), default="baseline")   # baseline / custom
    master: Mapped[str] = mapped_column(String(64), default="")     # 公司母版；空 = 没有母版
    customization_id: Mapped[int | None] = mapped_column(ForeignKey("customizations.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")   # pending / drafting / drafted / manual / failed
    section_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)          # 起草结果：forms 表单、gaps 对应差距（短语）
    error: Mapped[str] = mapped_column(String(200), default="")     # 失败类别，不含原文
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
