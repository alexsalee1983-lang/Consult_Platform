from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow


class MandayEntry(Base):
    """issue 1229 ③（迁移 0095）：人日——项目 × 人 × 周（周一）。estimated 由平台内记录现算后存档，
    confirmed 以本人确认数为准；不列 Agent 行。规则只在 app/project/plan_mandays.py。"""

    __tablename__ = "manday_entries"
    __table_args__ = (UniqueConstraint("project_id", "username", "week"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    username: Mapped[str] = mapped_column(String(64))
    week: Mapped[date] = mapped_column(Date)
    estimated: Mapped[float] = mapped_column(Float, default=0)
    confirmed: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PlanVersion(Base):
    """issue 1229 ③：调整计划 / 日程——每次保存版本 +1（无记录即 v1）。end_shift_days 结项推迟天数，
    超合同工期自动登记“时间”类变更（change_order_id）；summary 已过机密级检测。"""

    __tablename__ = "plan_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    summary: Mapped[str] = mapped_column(String(200))
    shift_days: Mapped[int] = mapped_column(Integer, default=0)
    end_shift_days: Mapped[int] = mapped_column(Integer, default=0)
    client_meeting: Mapped[bool] = mapped_column(Boolean, default=False)
    over_contract: Mapped[bool] = mapped_column(Boolean, default=False)
    change_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GateSignoff(Base):
    """issue 1229 ④：签署后要客户确认的交付件（D4、D5）的约定签回日期与拒签记录。due 为空时按签署日 +3 天；
    refused 拒签，route 分流 content 内容 / scope 范围 / time 时间；reason 已过机密级检测，不进审计。"""

    __tablename__ = "gate_signoffs"
    __table_args__ = (UniqueConstraint("project_id", "deliverable_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    deliverable_code: Mapped[str] = mapped_column(String(8))
    due: Mapped[date | None] = mapped_column(Date, nullable=True)
    refused: Mapped[bool] = mapped_column(Boolean, default=False)
    route: Mapped[str] = mapped_column(String(16), default="")
    reason: Mapped[str] = mapped_column(String(500), default="")
    change_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ClientMeetingPlan(Base):
    """issue 1363 ①（迁移 0100）：交付设置“客户会议”表里和默认不一样的项——一场会一行（name 为会名）。
    arrangement：""（只改了日期）/ merged 与 merged_into 那场合并 / skipped 跳过 / added 项目经理加的会；
    on_date 为空时用主计划里的预计日。reason 已过机密级检测、只存库不进审计。规则只在 app/project/client_meetings.py。"""

    __tablename__ = "client_meeting_plans"
    __table_args__ = (UniqueConstraint("project_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(32))
    arrangement: Mapped[str] = mapped_column(String(16), default="")
    merged_into: Mapped[str] = mapped_column(String(32), default="")
    on_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    reason: Mapped[str] = mapped_column(String(200), default="")
    updated_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Handover(Base):
    """issue 1363 ②（迁移 0100）：团队转交——交出人的未处理待办（确认卡）、未签署交付件主写一并转给接手人。
    status draft 摘要草稿（Agent 生成，项目经理可改）/ done 已确认转交；summary 是项目区内容，不进审计。
    规则只在 app/project/handover.py。"""

    __tablename__ = "handovers"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    from_user: Mapped[str] = mapped_column(String(64))
    to_user: Mapped[str] = mapped_column(String(64))
    summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="draft")
    todos: Mapped[int] = mapped_column(Integer, default=0)
    deliverables: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ClientSideTask(Base):
    """issue 1372（迁移 0101）：客户侧要做的事——部门 × 周 × 小时（估）。访谈、预读由平台按日程和预读说明现算，
    这里只存项目经理补的事（资料补交、待确认、关口签字、会后确认、会务等）；采纳 Agent 调整建议即改 week。
    规则只在 app/project/client_side.py。"""

    __tablename__ = "client_side_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    dept: Mapped[str] = mapped_column(String(32))
    week: Mapped[date] = mapped_column(Date)
    hours: Mapped[float] = mapped_column(Float, default=0)
    label: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16), default="other")
    created_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ClientPreread(Base):
    """issue 1372（迁移 0101）：会前预读说明——一场会 × 一个部门一行：读什么、约几分钟、会上要做的决定、谁必须到。
    已过机密级检测，只存库不进审计。"""

    __tablename__ = "client_prereads"
    __table_args__ = (UniqueConstraint("project_id", "meeting", "dept"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    meeting: Mapped[str] = mapped_column(String(32))
    dept: Mapped[str] = mapped_column(String(32))
    material: Mapped[str] = mapped_column(String(200), default="")
    minutes: Mapped[int] = mapped_column(Integer, default=0)
    decision: Mapped[str] = mapped_column(String(200), default="")
    attendees: Mapped[str] = mapped_column(String(100), default="")
    updated_by: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ClientProfile(Base):
    """issue 1372（迁移 0101）：客户侧约定与对外格式——每项目一行。weekly_limit 启动会约定的客户每部门每周小时上限；
    language 交付语言、co_sign 联合署名、term_map 术语映射 [{ours, theirs}]（我方用词 → 客户叫法）。"""

    __tablename__ = "client_profiles"

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    weekly_limit: Mapped[float] = mapped_column(Float, default=4)
    language: Mapped[str] = mapped_column(String(16), default="中文")
    co_sign: Mapped[str] = mapped_column(String(64), default="")
    term_map: Mapped[list] = mapped_column(JSON, default=list)
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
