from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

PHASES = ["启动", "调研", "分析", "设计", "汇报", "验收"]


class DeliverableOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    code: str
    title: str
    status: str
    dropped: bool = False        # 五期 A57：项目经理确认整份去掉（get_project 填）
    stale: bool = False          # issue 1880：有章被标“需更新”（get_project 填）
    allowed_actions: list[str] = []   # issue 1880：resign = 已签且需更新时签署人可补签
    blocked_reason: str = ""
    drafter: str = ""            # issue 2048：起草（Agent 写入为“Agent · 某某审”）、复核、签署人显示名（get_project 填）
    reviewer: str = ""
    signer: str = ""


class ConfirmationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    kind: str
    title: str
    agent: str
    status: str
    project_code: str = ""
    agent_code: str = ""
    options: list[dict] = []          # [{"key": "A", "text": "……"}]
    recommendation: str = ""
    reason: str = ""
    impact: str = ""
    deliverable_code: str = ""
    section_seq: int | None = None
    created_by: str = ""
    created_at: datetime | None = None
    choice: str = ""
    resolution: str = ""
    resolved_by: str = ""
    resolved_at: datetime | None = None
    allowed_actions: list[str] = []   # 六期 F1：当前用户可执行的操作（resolve），blocked_reason 为不能做的原因
    blocked_reason: str = ""


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    code: str
    service: str
    industry: str
    tier: str
    org_type: str = ""
    org_type_name: str = ""
    phase: int
    phase_name: str = ""
    week: int
    total_weeks: int
    posture_score: int | None
    next_milestone: str
    open_confirmations: int = 0
    # 保留与删除（M4 ①）：retention_state = active 未验收 / retained / due_soon 到期前 30 天内 / due 已到期
    accepted_on: date | None = None
    retention_months: int = 6
    deletion_due_on: date | None = None
    retention_state: str = "active"
    days_to_deletion: int | None = None
    flowback_allowed: bool = True           # False：客户不同意回流（M4 ②）
    # 四期 A42：暂停（冻结关口与提醒）、终止 / 提前结项
    paused_on: date | None = None
    pause_reason: str = ""
    terminated_on: date | None = None
    terminate_kind: str = ""
    # 立项快照（二期 A3）：产品、所选模块、产品配置版本
    product: str = ""
    product_name: str = ""
    modules: list[dict] = []
    product_version: str = ""
    expert_pending: list[str] = []          # 待专家复核的产品、模块代号（公开方法版 v0，决策记录 2026-11-18）
    depth: str = "standard"                 # 六期 #1128 咨询档位：standard 标准保护 / deep 深度交付（工序树、报价估算）
    template_pack: dict | None = None       # 六期 A218：立项时套用的产品模板包 {product, version}；老项目为空


class ProjectDetail(ProjectOut):
    deliverables: list[DeliverableOut]
    confirmations: list[ConfirmationOut]
    allowed_actions: list[str] = []   # 六期 F1：manage = 本项目项目经理专属设置（保留期、暂停、结项、成员调整）
    blocked_reason: str = ""


class ResolveIn(BaseModel):
    """选一个选项（choice），或写意见（resolution），或两者都有。"""
    choice: str = Field(default="", max_length=1)
    resolution: str = Field(default="", max_length=2000)


class GuardIn(BaseModel):
    text: str = Field(max_length=200_000)


class FindingOut(BaseModel):
    kind: str
    label: str
    excerpt: str


class GuardOut(BaseModel):
    blocked: bool
    summary: str
    findings: list[FindingOut]


class ChatIn(BaseModel):
    project_code: str
    message: str = Field(min_length=1, max_length=20_000)
    level: str = Field(default="standard", pattern="^(reasoning|standard|light)$")


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    hash: str | None = None   # 为空表示哈希链启用前的旧记录
    at: datetime
    actor: str
    project_code: str
    action: str
    result: str
    detail: str
