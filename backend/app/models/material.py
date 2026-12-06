"""六期 A108：资料清单台账（⑦ 资料与自评回收，迁移 0085）。

一行 = 项目里一条资料清单项的回收状态。状态只五种（docs/项目交付整体框架.md v0.3 ⑦）：
missing 未提供 / offline 已收未传 / stored 已入库 / substitute 替代 / 不适用 / blocked 被拦截退回。
没有行即“未提供”。文件本身只经 evidence.upload_document 进项目区（storage.py），这里只记证据编号；
note 只写替代 / 不适用的简短说明，过机密级检测，不进审计。
"""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow

MATERIAL_STATUS = {"missing": "未提供", "offline": "已收未传", "stored": "已入库",
                   "substitute": "替代 / 不适用", "blocked": "被拦截退回"}


class MaterialReceipt(Base):
    __tablename__ = "material_receipts"
    __table_args__ = (UniqueConstraint("project_id", "item_code", name="uq_material_receipts_item"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    item_code: Mapped[str] = mapped_column(String(32))                  # 资料清单隐藏编号（M-01 / M-xxxxxxxx）
    status: Mapped[str] = mapped_column(String(16), default="missing")
    evidence_code: Mapped[str] = mapped_column(String(16), server_default="")   # 已入库时的 D-xx
    note: Mapped[str] = mapped_column(String(200), server_default="")
    blocked_count: Mapped[int] = mapped_column(Integer, server_default="0")    # 被机密级检测拦下的次数
    updated_by: Mapped[str] = mapped_column(String(64), server_default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
