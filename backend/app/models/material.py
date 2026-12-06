"""六期 A108：资料清单台账（⑦ 资料与自评回收，迁移 0085）。

一行 = 项目里一条资料清单项的回收状态。状态只五种（docs/项目交付整体框架.md v0.3 ⑦）：
missing 未提供 / offline 已收未传 / stored 已入库 / substitute 替代 / 不适用 / blocked 被拦截退回。
没有行即“未提供”。文件本身只经 evidence.upload_document 进项目区（storage.py），这里只记证据编号；
note 只写替代 / 不适用的简短说明，过机密级检测，不进审计。
"""
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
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
    due_on: Mapped[date | None] = mapped_column(Date, nullable=True)            # 客户承诺提供日期（到期进催收）
    facts_code: Mapped[str] = mapped_column(String(16), server_default="")     # 已抽过事实的证据编号（第三段）
    updated_by: Mapped[str] = mapped_column(String(64), server_default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


CHASE_STATUS = {"drafting": "起草中", "draft": "待审", "ready": "待发"}


class MaterialChase(Base):
    """资料催收函（A108 第二段）：到期未提供 / 被拦截退回的清单项由咨询协调 Agent 拟稿（后台任务），
    项目成员审一下“一键发接口人”= 标为待发（平台不外发，由顾问经公司渠道发出）。
    正文只含资料名、承诺日期和接口人岗位，过机密级检测；审计不记正文。"""

    __tablename__ = "material_chases"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    items: Mapped[str] = mapped_column(String(400), server_default="")       # 清单项编号，逗号分隔
    recipient: Mapped[str] = mapped_column(String(64), server_default="")    # 接口人（岗位）
    body: Mapped[str] = mapped_column(Text, server_default="")
    status: Mapped[str] = mapped_column(String(16), default="drafting")
    drafted_by: Mapped[str] = mapped_column(String(64), server_default="")   # Agent 代号；Agent 不可用时 platform（模板）
    created_by: Mapped[str] = mapped_column(String(64), server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_by: Mapped[str] = mapped_column(String(64), server_default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
