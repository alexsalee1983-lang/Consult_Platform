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
