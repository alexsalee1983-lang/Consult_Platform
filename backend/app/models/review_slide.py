from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow as _now


class ReviewSlide(Base):
    """评审 PPT 工作台的人工改字与批注（六期 A246，迁移 0114；总成 v3.5 5.14.2）：一行一页幻灯。

    幻灯正文平时由程序从目标方案、路线图、取舍决策卡现算（app/project/review_deck.py），这里只存顾问改过的页：
    改后标题、要点、演讲备注与版本号；base_sha 是改字时上游现算内容的摘要，上游再变即“需更新”。
    comments 是右栏批注（过机密级检测）。删除项目时一并删除。
    """

    __tablename__ = "review_slides"
    __table_args__ = (UniqueConstraint("project_id", "slide_key", name="uq_review_slide"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    slide_key: Mapped[str] = mapped_column(String(16))
    edited: Mapped[bool] = mapped_column(default=False)
    title: Mapped[str] = mapped_column(String(100), default="")
    points: Mapped[list] = mapped_column(JSON, default=list)
    notes: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=0)
    base_sha: Mapped[str] = mapped_column(String(64), default="")
    edited_by: Mapped[str] = mapped_column(String(64), default="")
    comments: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
