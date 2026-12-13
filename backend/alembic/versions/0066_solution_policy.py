"""五期 C6②：登记方案与制度设计 solution-policy-designer 及授权。

- agents/roles/solution-policy-designer.md（replaces solution-designer、policy-drafter）：交付侧，授权取两个旧 Agent
  的并集，与 md 的 tools 一致：知识检索、依据查询、读项目区（含查证据、发确认卡）、控制映射查询、文档生成；
  不新增写入类工具。
- 旧代号本迁移不停用：solpol.yaml 及各产品评测集前后对比通过、经负责人确认后另写迁移停用，届时旧代号经
  app/agents/roster.resolve 自动转到新代号（与 C6① 0045 → 0065 同法）。

Revision ID: 0066_solution_policy
Revises: 0065_retire_c6_first
Create Date: 2026-12-01
"""
from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision: str = "0066_solution_policy"
down_revision: str | None = "0065_retire_c6_first"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CODE = "solution-policy-designer"
TOOLS = ["kb.search", "basis.lookup", "project.read", "project.evidence", "confirm.create", "kb.mapping",
         "doc.generate"]


def upgrade() -> None:
    agents = sa.table("agents", sa.column("code", sa.String), sa.column("name", sa.String),
                      sa.column("side", sa.String), sa.column("phase", sa.String), sa.column("enabled", sa.Boolean))
    op.bulk_insert(agents, [{"code": CODE, "name": "方案与制度设计", "side": "delivery", "phase": "三期",
                             "enabled": True}])
    grants = sa.table("agent_tool_grants", sa.column("agent_code", sa.String), sa.column("tool_code", sa.String),
                      sa.column("granted_by", sa.String), sa.column("granted_at", sa.DateTime(timezone=True)))
    now = datetime.now(timezone.utc)
    op.bulk_insert(grants, [{"agent_code": CODE, "tool_code": t, "granted_by": "migration:0066", "granted_at": now}
                            for t in TOOLS])


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM agent_tool_grants WHERE agent_code = :c").bindparams(c=CODE))
    op.execute(sa.text("DELETE FROM agents WHERE code = :c").bindparams(c=CODE))
