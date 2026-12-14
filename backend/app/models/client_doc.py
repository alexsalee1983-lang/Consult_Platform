from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow as _now


class ClientSignProof(Base):
    """客户签字凭证（四期 A42，迁移 0064）：范围确认单、验收单签字页回传只记状态，不存正文和文件。

    规则只在 app/project/client_docs.py：文件过机密级检测后丢弃，只留签字日期、页数、大小和摘要哈希。
    """

    __tablename__ = "client_sign_proofs"
    __table_args__ = (UniqueConstraint("project_id", "sha256", name="uq_sign_proof_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))          # scope 范围确认单 / acceptance 验收单
    signed_on: Mapped[date] = mapped_column(Date)
    pages: Mapped[int] = mapped_column(Integer)
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ClientAck(Base):
    """客户确认记录（五期 A69，迁移 0071）：D4、D5 签署后客户确认的轻量关口证据，不加签字流程。

    规则只在 app/project/client_ack.py：一般档上传客户确认邮件或会议纪要（过机密级检测后经 storage.py 存项目区），
    严格保护只收去标识摘要卡编号（S-xx），不收文件；记确认人角色（固定选项，不写姓名）、确认日期、确认范围。
    """

    __tablename__ = "client_acks"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    deliverable_code: Mapped[str] = mapped_column(String(8))
    source: Mapped[str] = mapped_column(String(16))         # email 确认邮件 / minutes 会议纪要 / card 摘要卡（严格保护）
    role: Mapped[str] = mapped_column(String(16))           # 确认人角色键，见 client_ack.ROLES
    confirmed_on: Mapped[date] = mapped_column(Date)
    scope: Mapped[str] = mapped_column(String(200))         # 确认范围（过 guard），如“全文”“第 2、3 章”
    object_key: Mapped[str] = mapped_column(String(200), default="")   # 一般档的原件；严格保护为空
    card_code: Mapped[str] = mapped_column(String(16), default="")     # 严格保护的摘要卡编号 S-xx
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
