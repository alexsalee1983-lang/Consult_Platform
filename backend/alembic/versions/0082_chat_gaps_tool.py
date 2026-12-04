"""六期 A87：顾问对话只读工具“查缺口”help.gaps 及授权。

读取类、项目区（知识侧 Agent 按硬规则不能用）；授权与 A85（迁移 0080）同一批现役交付侧 Agent。
负责人 2026-12-04“ok”（顾问对话功能五类与边界）。迁移号 0082 待统筹确认（0081 已由 #734 A86 使用）。

Revision ID: 0082_chat_gaps_tool
Revises: 0080_chat_help_tools（main 链头）
Create Date: 2026-12-04
"""
from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision: str = "0082_chat_gaps_tool"
down_revision: str | None = "0080_chat_help_tools"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AGENTS = ("consult-coordinator", "research-interview", "compliance-basis", "solution-policy-designer",
          "report-writer", "qa-reviewer")


def upgrade() -> None:
    tools = sa.table("tools", sa.column("code", sa.String), sa.column("name", sa.String),
                     sa.column("zone", sa.String), sa.column("access", sa.String))
    op.bulk_insert(tools, [{"code": "help.gaps", "name": "查缺口", "zone": "project", "access": "read"}])
    grants = sa.table("agent_tool_grants", sa.column("agent_code", sa.String), sa.column("tool_code", sa.String),
                      sa.column("granted_by", sa.String), sa.column("granted_at", sa.DateTime(timezone=True)))
    now = datetime.now(timezone.utc)
    op.bulk_insert(grants, [{"agent_code": a, "tool_code": "help.gaps", "granted_by": "migration:0082",
                             "granted_at": now} for a in AGENTS])


def downgrade() -> None:
    op.execute("DELETE FROM agent_tool_grants WHERE tool_code = 'help.gaps'")
    op.execute("DELETE FROM tools WHERE code = 'help.gaps'")
