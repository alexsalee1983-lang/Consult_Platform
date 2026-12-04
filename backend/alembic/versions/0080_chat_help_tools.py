"""六期 A85：顾问对话只读工具“为什么被拦”help.why_blocked、“我的待办”help.my_tasks 及授权。

都是读取类、项目区（知识侧 Agent 按硬规则不能用）；授权给对话能路由到的现役交付侧 Agent
（app/agents/route.py 与 roster.NINE：咨询协调、调研访谈、依据与差距、方案与制度设计、报告撰写、质量审核）。
已停用的旧代号调用时转到新代号，不另授权。负责人 2026-12-04“ok”（顾问对话功能五类与边界）。

Revision ID: 0080_chat_help_tools
Revises: 0071_client_acks（main 链头）
Create Date: 2026-12-04
"""
from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision: str = "0080_chat_help_tools"
down_revision: str | None = "0071_client_acks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TOOLS = (("help.why_blocked", "为什么被拦"), ("help.my_tasks", "我的待办"))
AGENTS = ("consult-coordinator", "research-interview", "compliance-basis", "solution-policy-designer",
          "report-writer", "qa-reviewer")


def upgrade() -> None:
    tools = sa.table("tools", sa.column("code", sa.String), sa.column("name", sa.String),
                     sa.column("zone", sa.String), sa.column("access", sa.String))
    op.bulk_insert(tools, [{"code": c, "name": n, "zone": "project", "access": "read"} for c, n in TOOLS])
    grants = sa.table("agent_tool_grants", sa.column("agent_code", sa.String), sa.column("tool_code", sa.String),
                      sa.column("granted_by", sa.String), sa.column("granted_at", sa.DateTime(timezone=True)))
    now = datetime.now(timezone.utc)
    op.bulk_insert(grants, [{"agent_code": a, "tool_code": c, "granted_by": "migration:0080", "granted_at": now}
                            for a in AGENTS for c, _ in TOOLS])


def downgrade() -> None:
    op.execute("DELETE FROM agent_tool_grants WHERE tool_code IN ('help.why_blocked', 'help.my_tasks')")
    op.execute("DELETE FROM tools WHERE code IN ('help.why_blocked', 'help.my_tasks')")
