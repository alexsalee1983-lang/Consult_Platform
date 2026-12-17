"""六期 v3.5 5.15（#1585，迁移 0112）：现场调研要点、追问清单、取证矩阵人改格子。规则只在 app/project/research.py。

research_points 要点：一句话陈述（≤80 字，过机密级检测，不写人名）+ 检查点 + 来源部门 + 证据状态；status draft 待确认 /
confirmed / deleted（软删，编号保留）/ merged（merged_into 指主条）。项目区客户数据，随项目删除，审计只记编号与计数。
research_asks 追问清单：来源 note 速记“待追问” / card 没问完的题卡 / matrix 取证矩阵缺口 / conflict 矛盾保留；
target_meeting_id 为空 = 书面追问表。research_cells：取证矩阵格子人改态（有行 = 人改，删行 = 恢复）；
source="*" 的行 = 整行“放弃 / 转后补”（关口第六条 (a) 的豁免，带理由）；checkpoint 空、source=coverage_min 的行存取证覆盖率阈值。
"""
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import false as sql_false

from ..core.db import Base, utcnow


class ResearchPoint(Base):
    __tablename__ = "research_points"
    __table_args__ = (UniqueConstraint("project_id", "code", name="uq_research_points_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    code: Mapped[str] = mapped_column(String(24))                       # I-03-02，编号不复用
    statement: Mapped[str] = mapped_column(String(200))
    checkpoint: Mapped[str] = mapped_column(String(64), server_default="")
    dept: Mapped[str] = mapped_column(String(64), server_default="")
    role_layer: Mapped[str] = mapped_column(String(32), server_default="")
    kind: Mapped[str] = mapped_column(String(8), server_default="fact")          # fact / gap
    evidence_state: Mapped[str] = mapped_column(String(12), server_default="said")   # said / evidenced / verified / conflict
    lead_names: Mapped[list] = mapped_column(JSON, default=list)
    source_items: Mapped[list] = mapped_column(JSON, default=list)      # 速记条目编号
    sessions: Mapped[list] = mapped_column(JSON, default=list)          # 场次编号（meetings.id）
    conflict_with: Mapped[list] = mapped_column(JSON, default=list)     # 矛盾的另一方要点编号
    merged_into: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(12), server_default="draft")
    rev: Mapped[int] = mapped_column(Integer, server_default="0")
    agent_made: Mapped[bool] = mapped_column(Boolean, server_default=sql_false())
    confirmed_by: Mapped[str] = mapped_column(String(64), server_default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ResearchAsk(Base):
    __tablename__ = "research_asks"
    __table_args__ = (UniqueConstraint("project_id", "code", name="uq_research_asks_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    code: Mapped[str] = mapped_column(String(16))                       # Z-01
    checkpoint: Mapped[str] = mapped_column(String(64), server_default="")
    dept: Mapped[str] = mapped_column(String(64), server_default="")
    kind: Mapped[str] = mapped_column(String(12))                       # confirm 本场先确认 / evidence 要证据 / ask 追问
    text: Mapped[str] = mapped_column(String(300), server_default="")
    origin: Mapped[str] = mapped_column(String(12))                     # note / card / matrix / conflict
    origin_ref: Mapped[str] = mapped_column(String(32), server_default="")
    target_meeting_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(12), server_default="open")   # open / closed / dropped
    reason: Mapped[str] = mapped_column(String(200), server_default="")
    created_by: Mapped[str] = mapped_column(String(64), server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ResearchCell(Base):
    __tablename__ = "research_cells"
    __table_args__ = (UniqueConstraint("project_id", "checkpoint", "source", name="uq_research_cells_cell"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    checkpoint: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(12))                      # 格子五态之一；source="*" 时 waived 整行放弃 / 转后补
    note: Mapped[str] = mapped_column(String(200), server_default="")   # 放弃 / 转后补的理由（过机密级检测）
    set_by: Mapped[str] = mapped_column(String(64))
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
