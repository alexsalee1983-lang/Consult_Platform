"""六期 #1485：新工具“写升版候选” baseline.propose（配置区 config，只写候选）及授权知识建设与萃取。

模板 / 产品基线升版候选中“依据变了”“复盘沉淀”两类由 kb-builder 起草，只出待业务负责人审批的候选卡（不生效）；
交付侧 Agent 写配置区由工具层硬规则拦下（app/agents/tools.py violates_hard_rule）。

Revision ID: 0106_baseline_propose_tool
Revises: 0105_roster_names（#1508，先合）
"""
from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision: str = "0106_baseline_propose_tool"
down_revision: str | None = "0105_roster_names"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AGENTS = ("kb-builder",)


def upgrade() -> None:
    tools = sa.table("tools", sa.column("code", sa.String), sa.column("name", sa.String),
                     sa.column("zone", sa.String), sa.column("access", sa.String))
    op.bulk_insert(tools, [{"code": "baseline.propose", "name": "写升版候选", "zone": "config", "access": "write"}])
    grants = sa.table("agent_tool_grants", sa.column("agent_code", sa.String), sa.column("tool_code", sa.String),
                      sa.column("granted_by", sa.String), sa.column("granted_at", sa.DateTime(timezone=True)))
    now = datetime.now(timezone.utc)
    op.bulk_insert(grants, [{"agent_code": a, "tool_code": "baseline.propose", "granted_by": "migration:0106",
                             "granted_at": now} for a in AGENTS])


def downgrade() -> None:
    op.execute("DELETE FROM agent_tool_grants WHERE tool_code = 'baseline.propose'")
    op.execute("DELETE FROM tools WHERE code = 'baseline.propose'")
