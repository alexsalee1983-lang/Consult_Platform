"""四期 E2①：调研助手平台侧（迁移 0056）。规则只在 app/project/survey.py。

survey_questions 题库：全局，不连项目、不含客户信息（E1 题库文件导入，正文由线 2 出）。
survey_packs 调研包：按项目画像选题生成，存题号清单和包哈希，不存回传原文。
survey_answers 回传答案：封闭题程序直转“事实”（fact_status pending 待确认 / auto 自动确认 / confirmed 人工确认 /
superseded 被同题另一条确认取代）；0057 起即答案池：每条记来源渠道 channel、可信度来源 source、抽检状态 spot_check；
survey_selfeval_packs 客户自评包（0058）：从调研包按受访角色派生，记版本、包哈希、截止日、发出时间、提醒阶段和导入的答案编号；
口令和答卷原文不存。
“不清楚”只计数不成事实；开放题只存过了检查的文字（严格保护按摘要卡规则检查）。确认只记确认人角色，不记姓名。
"""
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import false as sql_false
from sqlalchemy.sql import true as sql_true

from ..core.db import Base, utcnow


class SurveyQuestion(Base):
    __tablename__ = "survey_questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    qid: Mapped[str] = mapped_column(String(32), unique=True, index=True)   # SOC-ORG-001
    control: Mapped[str] = mapped_column(String(64), index=True)            # 所属控制项
    kind: Mapped[str] = mapped_column(String(8))                            # closed / open
    text: Mapped[str] = mapped_column(Text)
    options: Mapped[list] = mapped_column(JSON, default=list)               # [{"key": "A", "label": 可观察状态}]，不含 X
    products: Mapped[list] = mapped_column(JSON, default=list)              # 空 = 全部产品
    industries: Mapped[list] = mapped_column(JSON, default=list)            # 空 = 全部行业
    variants: Mapped[dict] = mapped_column(JSON, default=dict)              # {行业: 行业题面}（E1 industry_variants）
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=sql_true())
    unclear_count: Mapped[int] = mapped_column(Integer, server_default="0")
    key_control: Mapped[bool] = mapped_column(Boolean, server_default=sql_false())   # 关键控制项总是人工确认（0057）
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SurveyPack(Base):
    __tablename__ = "survey_packs"
    __table_args__ = (UniqueConstraint("project_id", "code", name="uq_survey_packs_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    code: Mapped[str] = mapped_column(String(16))                 # P-01
    pack_hash: Mapped[str] = mapped_column(String(64))
    tier: Mapped[str] = mapped_column(String(16))
    qids: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    returned: Mapped[int] = mapped_column(Integer, server_default="0")   # 回传次数


class SurveyAnswer(Base):
    __tablename__ = "survey_answers"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    pack_id: Mapped[int] = mapped_column(ForeignKey("survey_packs.id"), index=True)
    qid: Mapped[str] = mapped_column(String(32), index=True)
    control: Mapped[str] = mapped_column(String(64))
    respondent_role: Mapped[str] = mapped_column(String(32))     # 受访角色，如“安全运营负责人”，不写姓名
    kind: Mapped[str] = mapped_column(String(8))                  # closed / open
    value: Mapped[str] = mapped_column(String(16), server_default="")   # 封闭题选项键
    text: Mapped[str] = mapped_column(Text, server_default="")          # 开放题文字（已过检查）
    fact_status: Mapped[str] = mapped_column(String(16), server_default="")   # 见模块说明；开放题为空
    channel: Mapped[str] = mapped_column(String(16), server_default="onsite")  # 来源渠道（0057）
    source: Mapped[str] = mapped_column(String(16), server_default="oral")     # 可信度来源（0057）
    spot_check: Mapped[str] = mapped_column(String(16), server_default="")     # 自动确认的抽检状态（0057）
    conflict: Mapped[bool] = mapped_column(Boolean, server_default=sql_false())
    confirmed_role: Mapped[str] = mapped_column(String(32), server_default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SelfEvalPack(Base):
    __tablename__ = "survey_selfeval_packs"
    __table_args__ = (UniqueConstraint("project_id", "code", name="uq_survey_selfeval_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    pack_id: Mapped[int] = mapped_column(ForeignKey("survey_packs.id"), index=True)
    code: Mapped[str] = mapped_column(String(16))                 # S-01
    version: Mapped[int] = mapped_column(Integer, server_default="1")   # 同一调研包同一角色第几版
    respondent_role: Mapped[str] = mapped_column(String(32))
    pack_hash: Mapped[str] = mapped_column(String(64))            # 自评包明文（不含哈希）的 SHA-256
    qids: Mapped[list] = mapped_column(JSON, default=list)
    due_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), server_default="issued")   # issued / sent / imported / superseded
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    remind_stage: Mapped[int] = mapped_column(Integer, server_default="0")    # 0 / 1 前一天 / 2 当天 / 3 逾期升级
    imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    answer_ids: Mapped[list] = mapped_column(JSON, default=list)              # 本次导入的答案编号（撤销用）
    unclear_qids: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class D2Basis(Base):
    """五期 A58：D2 调研包的生成依据（只有顾问知道的：重点深挖、不访谈范围、受访人），迁移 0070。

    每项目一行；D2 由程序按 D1、产品配置、题库和本依据生成，改依据即重新生成（规则见 app/project/d2pack.py）。
    受访人只存称呼（如“张某”），严格保护不收；项目删除时随调研数据一并删除。
    """
    __tablename__ = "d2_bases"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), unique=True)
    focus: Mapped[str] = mapped_column(Text, default="")              # 重点深挖
    exclude: Mapped[str] = mapped_column(Text, default="")            # 不访谈范围
    interviewees: Mapped[dict] = mapped_column(JSON, default=dict)    # 受访角色 → 受访人称呼
    rev: Mapped[int] = mapped_column(Integer, default=0, server_default="0")   # A199：保存修订号，每次保存加 1
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SurveyPrepItem(Base):
    """六期 A105：⑥ 调研准备工作清单（问卷题与资料清单项），迁移 0083。

    按项目范围从题库和产品资料清单选出（origin standard），std_text 存标准版题面便于“只看改动”和恢复；
    Agent 改写的题面 rewritten=True 显示“待核对”，顾问核对或改过即清。删除只置 status=deleted 并写一句理由。
    规则见 app/project/survey_prep.py；项目删除时随调研数据一并删除。
    """
    __tablename__ = "survey_prep_items"
    __table_args__ = (UniqueConstraint("project_id", "kind", "code", name="uq_survey_prep_items_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))                     # question / material
    code: Mapped[str] = mapped_column(String(32))                     # 题号或资料编号（与 A107 隐藏编号一致）
    origin: Mapped[str] = mapped_column(String(16))                   # standard / bank / custom
    status: Mapped[str] = mapped_column(String(16), server_default="active")   # active / deleted
    control: Mapped[str] = mapped_column(String(64), server_default="")        # 关联评估项（控制项）
    domain: Mapped[str] = mapped_column(String(64), server_default="")
    channel: Mapped[str] = mapped_column(String(16), server_default="")        # 题库获取渠道，定答案去向
    std_text: Mapped[str] = mapped_column(Text, server_default="")             # 标准版题面（自建项为空）
    text: Mapped[str] = mapped_column(Text)
    rewritten: Mapped[bool] = mapped_column(Boolean, server_default=sql_false())   # Agent 改写，待核对
    prefill: Mapped[str] = mapped_column(Text, server_default="")              # 预填值（答案池已有的）
    prefill_source: Mapped[str] = mapped_column(String(64), server_default="")
    delete_reason: Mapped[str] = mapped_column(String(200), server_default="")
    # 六期 A241（迁移 0112）：问卷页内增删改与增量补发，规则见 app/project/survey_qedit.py
    options: Mapped[list | None] = mapped_column(JSON, nullable=True)          # [{"key","text","level"}]；空 = 用题库
    role: Mapped[str] = mapped_column(String(32), server_default="")            # 建议填写角色
    skip_if: Mapped[str] = mapped_column(String(200), server_default="")        # 跳题条件
    position: Mapped[int] = mapped_column(Integer, server_default="0")          # 部门内排序
    dept: Mapped[str] = mapped_column(String(64), server_default="")            # 所属部门（空 = 未分部门）
    human: Mapped[bool] = mapped_column(Boolean, server_default=sql_false())    # 人改
    ver: Mapped[int] = mapped_column(Integer, server_default="0")               # 改动所属问卷版本（0 = 发放前）
    updated_by: Mapped[str] = mapped_column(String(64), server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SurveyPrepChange(Base):
    """六期 A105：调研准备的人工改动记录 = 回知识中心的候选（B73 消费，candidate pending → 由 B73 处理）。

    只记动作、理由（已过机密级检测）、改后文字长度与哈希，正文以工作清单为准，不另存。
    """
    __tablename__ = "survey_prep_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("survey_prep_items.id"), index=True)
    action: Mapped[str] = mapped_column(String(16))                   # edit / check / add / delete / restore
    reason: Mapped[str] = mapped_column(String(200), server_default="")
    text_length: Mapped[int] = mapped_column(Integer, server_default="0")
    text_hash: Mapped[str] = mapped_column(String(64), server_default="")
    candidate: Mapped[str] = mapped_column(String(16), server_default="pending")   # pending / taken（B73）
    actor: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SurveyQIssue(Base):
    """六期 A241：按部门的问卷发放记录（迁移 0112）。v1 全量，之后每次改动只增量补发（kind delta，codes 只含改动的题）。

    只存版本、题号清单与文件哈希，不存文件正文和答案；项目删除时随调研数据一并删除。
    """
    __tablename__ = "survey_q_issues"
    __table_args__ = (UniqueConstraint("project_id", "dept", "version", name="uq_survey_q_issues_ver"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    dept: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(8))                      # full / delta
    codes: Mapped[list] = mapped_column(JSON, default=list)
    file_hash: Mapped[str] = mapped_column(String(64), server_default="")
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
