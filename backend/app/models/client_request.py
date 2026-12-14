from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow


class ClientRequest(Base):
    """客户要求与安全事件通知台账（#1237 G2，迁移 0093）。

    kind：local_only 资料改仅现场使用 / to_strict 项目改严格保护 / access_log 查看访问记录摘要 /
    opt_out 不参与经验积累（以上 5 个工作日内落实）/ incident 安全事件（发现后 24 小时内通知客户）。
    提前删除走 app/project/deletion.py 原有流程（10 个工作日），不在这里重复登记。
    ref 只写客户通知文号或事件编号（过机密级检测，不写客户名称、不写事件经过）；done_ref 写落实凭证或通知方式与时间。
    规则只在 app/project/client_requests.py。"""

    __tablename__ = "client_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    ref: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))     # 收到要求 / 发现事件的时间
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(8), default="open")             # open / done
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    done_by: Mapped[str] = mapped_column(String(64), default="")
    done_ref: Mapped[str] = mapped_column(String(64), default="")
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
