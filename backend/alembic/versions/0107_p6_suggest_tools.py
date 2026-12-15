"""六期 A206（#1492）：登记只读 / 只出建议的项目区工具 project.facts、reflow.suggest、import.match 及授权。

依据：总成 5.5、架构设计第五节、模块约定工具约定、工序 v2 5.1 / 5.5；负责人 12-15“同意所有”（#1481 审视建议）。
- project.facts（读项目全景）：授权同“读项目区”，现役 6 个交付侧 Agent；
- reflow.suggest（建议回流去向）：咨询协调、调研访谈、报告与客户沟通；
- import.match（导入归类）：咨询协调、调研访谈；运行时再按件型分（调研记录 → 调研访谈，签回件、会议记录 → 咨询协调）。
三个都是 project 区 read：知识侧 Agent 由硬规则拦下；写全景、提交回流、导入写回由平台规则执行。
已停用的旧代号调用时转到新代号，不另授权。

Revision ID: 0107_p6_suggest_tools
Revises: 0104_audit_project_idx（main 链头；0105、0106 在未合并 PR #1508、#1541，后合并的一方改链）
Create Date: 2026-12-15
"""
from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision: str = "0107_p6_suggest_tools"
down_revision: str | None = "0104_audit_project_idx"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TOOLS = (("project.facts", "读项目全景"), ("reflow.suggest", "建议回流去向"), ("import.match", "导入归类"))
DELIVERY = ("consult-coordinator", "research-interview", "compliance-basis", "solution-policy-designer",
            "report-writer", "qa-reviewer")
GRANTS = {"project.facts": DELIVERY,
          "reflow.suggest": ("consult-coordinator", "research-interview", "report-writer"),
          "import.match": ("consult-coordinator", "research-interview")}


def upgrade() -> None:
    tools = sa.table("tools", sa.column("code", sa.String), sa.column("name", sa.String),
                     sa.column("zone", sa.String), sa.column("access", sa.String))
    op.bulk_insert(tools, [{"code": c, "name": n, "zone": "project", "access": "read"} for c, n in TOOLS])
    grants = sa.table("agent_tool_grants", sa.column("agent_code", sa.String), sa.column("tool_code", sa.String),
                      sa.column("granted_by", sa.String), sa.column("granted_at", sa.DateTime(timezone=True)))
    now = datetime.now(timezone.utc)
    op.bulk_insert(grants, [{"agent_code": a, "tool_code": t, "granted_by": "migration:0107", "granted_at": now}
                            for t, agents in GRANTS.items() for a in agents])


def downgrade() -> None:
    op.execute("DELETE FROM agent_tool_grants WHERE tool_code IN ('project.facts', 'reflow.suggest', 'import.match')")
    op.execute("DELETE FROM tools WHERE code IN ('project.facts', 'reflow.suggest', 'import.match')")
