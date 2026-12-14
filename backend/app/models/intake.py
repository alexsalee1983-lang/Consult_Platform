"""立项与合同要点卡（四期 A32，迁移 0061；docs/交付链输入输出方案.md 4.1、4.6、4.7）。

- ContractCard：合同要点卡，项目基础数据，全程保留（合同原文照旧抽取后删除）。每个要点存
  {value, state, source}：state 为 verified 已核对 / unstated 合同未写明 / clarify 待与客户澄清 / extra 合同外新增。
  version 从 1 递增，只有补充协议或合同到达才出新版本，旧版保留；provisional = 先行启动的临时卡（依据不是合同）。
- ProjectAuthorization：授权台账，只记签署状态（附件编号、版本、日期、记录人），不存附件正文；每次变更追加一行，
  同一 kind 最新一行即当前状态。
规则只在 app/project/intake.py；审计只记事件，不记要点原文。
"""
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow


class ContractCard(Base):
    __tablename__ = "contract_cards"
    __table_args__ = (UniqueConstraint("project_id", "version", name="uq_contract_card_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    provisional: Mapped[bool] = mapped_column(Boolean, default=False)
    basis_kind: Mapped[str] = mapped_column(String(16))            # contract / award / letter / proposal / presales / email / manual
    status: Mapped[str] = mapped_column(String(16), default="draft")   # extracting / draft / checked / failed
    fields: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    checked_by: Mapped[str] = mapped_column(String(64), default="")
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # issue 1345（迁移 0099）：合同 / 应答书 / 售前纪要不一致项的决定 {要点键: contract/include/client}；
    # 项目经理“核对完成并锁定”后即范围基线（锁定后改动进变更）
    decisions: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    locked_by: Mapped[str] = mapped_column(String(64), server_default="")
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rev: Mapped[int] = mapped_column(Integer, default=0, server_default="0")   # A199：保存修订号，每次保存加 1


class ProjectAuthorization(Base):
    __tablename__ = "project_authorizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))                  # 见 app/project/intake.AUTH_KINDS
    status: Mapped[str] = mapped_column(String(16))                # signed 已签 / withdrawn 已撤回
    version: Mapped[str] = mapped_column(String(32), default="")   # 附件版本号
    signed_on: Mapped[date] = mapped_column(Date)
    recorded_by: Mapped[str] = mapped_column(String(64))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProjectNotice(Base):
    """issue 1345（迁移 0099）：项目组站内通知（不外发）。kind=daily 驻场日报，ref=日期；内容按天现算不落库，
    这里只记谁发的、发给谁、谁看过（看过即收“我的任务”卡）。同一天再发覆盖并重新提醒。"""

    __tablename__ = "project_notices"
    __table_args__ = (UniqueConstraint("project_id", "kind", "ref", name="uq_project_notice"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    ref: Mapped[str] = mapped_column(String(16))
    sent_by: Mapped[str] = mapped_column(String(64))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    recipients: Mapped[list] = mapped_column(JSON, default=list)
    read_by: Mapped[list] = mapped_column(JSON, default=list)
