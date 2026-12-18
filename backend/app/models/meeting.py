from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import false as sql_false

from ..core.db import Base, utcnow


class Meeting(Base):
    """客户会议回流（六期 A103，迁移 0083）：kind kickoff 启动会 / midterm 中期汇报 / review 方案评审；
    status open 回流中 / confirmed 项目经理已确认并刷新下游。规则只在 app/project/meetings.py。"""

    __tablename__ = "meetings"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="open")
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    confirmed_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 六期 A222（迁移 0111）：回流一键提交（单事务分发），提交后只能追加更正
    reflowed_by: Mapped[str] = mapped_column(String(64), server_default="")
    reflowed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 六期 v3.5 5.15（#1585，迁移 0112）：现场调研场次执行态（kind interview / observe / tech；计划时间读访谈日程）。
    # 规则只在 app/project/research.py。
    dept: Mapped[str] = mapped_column(String(64), server_default="")
    role_layer: Mapped[str] = mapped_column(String(32), server_default="")
    seq: Mapped[int] = mapped_column(Integer, server_default="0")             # 场次序号（要点编号 I-场次-序号）
    lead: Mapped[str] = mapped_column(String(64), server_default="")          # 本场主问
    scribe: Mapped[str] = mapped_column(String(64), server_default="")        # 记录人
    day: Mapped[date | None] = mapped_column(Date, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    wrapped_by: Mapped[str] = mapped_column(String(64), server_default="")
    wrapped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MeetingItem(Base):
    """确认项：类别 A～G、建议值与来源（没有来源的为“待补”）、结果 confirm 确认 / change 改为… / pending 待定、改后值。
    draft=True 是 Agent 从纪要预填、待人核对，核对（再点一次）后才生效。suggested、value 是项目区内容，不进审计。"""

    __tablename__ = "meeting_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    meeting_id: Mapped[int] = mapped_column(ForeignKey("meetings.id"), index=True)
    category: Mapped[str] = mapped_column(String(1))
    key: Mapped[str] = mapped_column(String(32))
    label: Mapped[str] = mapped_column(String(64))
    suggested: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(32), default="")
    result: Mapped[str] = mapped_column(String(16), default="")
    value: Mapped[str] = mapped_column(Text, default="")
    draft: Mapped[bool] = mapped_column(Boolean, default=False)
    decided_by: Mapped[str] = mapped_column(String(64), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 六期 A222（迁移 0111）：速记标签（逗号分隔，可多选，与 A～G 正交）、去向与目标、记为变更、行动项负责人 / 截止 / 完成。
    # 规则只在 app/project/meeting_reflow.py；严格保护项目条目只收占位符写法。
    tag: Mapped[str] = mapped_column(String(64), server_default="")
    dest: Mapped[str] = mapped_column(String(16), server_default="")
    dest_ref: Mapped[str] = mapped_column(String(60), server_default="")
    as_change: Mapped[bool] = mapped_column(Boolean, server_default=sql_false())
    owner: Mapped[str] = mapped_column(String(64), server_default="")
    due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 六期 v3.5 5.15（#1585，迁移 0112）：现场调研场次条目 kind note 速记 / card 题卡 / obs 观察项；
    # checkpoint_by agent / user / default；rev 乐观锁；committed_at 收尾锁定（之后只能追加更正）。
    kind: Mapped[str] = mapped_column(String(8), server_default="")
    checkpoint: Mapped[str] = mapped_column(String(64), server_default="")
    checkpoint_by: Mapped[str] = mapped_column(String(8), server_default="")
    lead_name: Mapped[str] = mapped_column(String(120), server_default="")    # 证据线索：只记文件名
    to_dept: Mapped[str] = mapped_column(String(64), server_default="")
    seq: Mapped[int] = mapped_column(Integer, server_default="0")
    rev: Mapped[int] = mapped_column(Integer, server_default="0")
    recorded_by: Mapped[str] = mapped_column(String(64), server_default="")
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MeetingEvent(Base):
    """回流刷新事件：确认后写给下游消费方（plan 主计划 / directory 通讯录 / collection 催收 / issues 问题清单 /
    auth_ledger 授权台账）；status open 待消费 / done 已消费。"""

    __tablename__ = "meeting_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    meeting_id: Mapped[int] = mapped_column(ForeignKey("meetings.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("meeting_items.id"))
    target: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[str] = mapped_column(String(16), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MeetingReturn(Base):
    """会后固定回流材料已回流登记（issue 1342，迁移 0098）：一行 = 本会这件材料已回流；没有行 = 未回流。
    材料清单与截止天数取产品配置 inputs.meeting_returns，规则只在 app/project/meeting_returns.py。"""

    __tablename__ = "meeting_returns"
    __table_args__ = (UniqueConstraint("meeting_id", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    meeting_id: Mapped[int] = mapped_column(ForeignKey("meetings.id"), index=True)
    key: Mapped[str] = mapped_column(String(32))
    returned_by: Mapped[str] = mapped_column(String(64))
    returned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ConfirmWhere(Base):
    """“请您确认”清单会上 / 会后打标（issue 1342，迁移 0098）：顾问改过的才有行，没有行按产品基线默认
    （app/project/kickoff_pack.AFTER）。where：on 会上 / after 会后；开会时会后项自动记“待定”进离线确认表。"""

    __tablename__ = "confirm_where"
    __table_args__ = (UniqueConstraint("project_id", "kind", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    key: Mapped[str] = mapped_column(String(32))
    where: Mapped[str] = mapped_column(String(8))
    set_by: Mapped[str] = mapped_column(String(64))
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
