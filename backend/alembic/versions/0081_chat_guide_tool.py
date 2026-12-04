"""六期 A86：顾问对话只读工具“平台帮助”help.guide 及授权。

检索使用者指导书（app/agents/chat_guide.py），不涉及项目数据，与 A85 一样按读取类、项目区登记（知识侧 Agent 不能用），
授权给对话能路由到的现役交付侧 Agent。负责人 2026-12-04“ok”（顾问对话功能五类与边界）。

Revision ID: 0081_chat_guide_tool
Revises: 0080_chat_help_tools（main 链头）
Create Date: 2026-12-04
"""
from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision: str = "0081_chat_guide_tool"
down_revision: str | None = "0080_chat_help_tools"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TOOLS = (("help.guide", "平台帮助"),)
AGENTS = ("consult-coordinator", "research-interview", "compliance-basis", "solution-policy-designer",
          "report-writer", "qa-reviewer")


def upgrade() -> None:
    tools = sa.table("tools", sa.column("code", sa.String), sa.column("name", sa.String),
                     sa.column("zone", sa.String), sa.column("access", sa.String))
    op.bulk_insert(tools, [{"code": c, "name": n, "zone": "project", "access": "read"} for c, n in TOOLS])
    grants = sa.table("agent_tool_grants", sa.column("agent_code", sa.String), sa.column("tool_code", sa.String),
                      sa.column("granted_by", sa.String), sa.column("granted_at", sa.DateTime(timezone=True)))
    now = datetime.now(timezone.utc)
    op.bulk_insert(grants, [{"agent_code": a, "tool_code": c, "granted_by": "migration:0081", "granted_at": now}
                            for a in AGENTS for c, _ in TOOLS])


def downgrade() -> None:
    op.execute("DELETE FROM agent_tool_grants WHERE tool_code = 'help.guide'")
    op.execute("DELETE FROM tools WHERE code = 'help.guide'")
