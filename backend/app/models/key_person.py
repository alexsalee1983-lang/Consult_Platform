from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow


class ProjectKeyPerson(Base):
    """客户关键人（六期 A167，迁移 0091；态度 / 关注、上次接触 #1353 迁移 0097）：联系方式、角色项目经理可改；signed 已出现在签回文件（只能置真），
    signer 授权书签字人（姓名只能经变更登记改）；status active 在任 / left 离任，换人时 replaced_by 指向新人。
    姓名、联系方式是项目区内容，不进审计。规则只在 app/project/key_persons.py。"""

    __tablename__ = "project_key_persons"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(64), default="")
    contact: Mapped[str] = mapped_column(String(64), default="")
    attitude: Mapped[str] = mapped_column(String(64), default="", server_default="")       # 态度 / 关注（#1353，迁移 0097）
    last_contact: Mapped[str] = mapped_column(String(64), default="", server_default="")   # 上次接触，如“01-05 电话”
    signed: Mapped[bool] = mapped_column(Boolean, default=False)
    signer: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(8), default="active")
    replaced_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
