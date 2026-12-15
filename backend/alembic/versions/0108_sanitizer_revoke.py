"""六期 #1490（Agent 规划审视建议 8）：收回脱敏审查 sanitizer 未使用的 kb.stage_write 授权。

脱敏审查定位为去标识工具内的模型复查（入库第 3 步），只由 kb/deid_agent.py 经 agents/call.py 调用，不经工具层，
按最小权限不授权任何工具；仍启用，不计入 9 个（roster.TOOL_LAYER）。负责人 12-15“同意所有。”（#1481）。
迁移号 0108：0105、0106、0107 已由 #1508、#1541、#1545 占用；down_revision 写当前 main 的头 0104，后合并的一方改链。回滚：恢复迁移 0006 的那条授权。

Revision ID: 0108_sanitizer_revoke
Revises: 0104_audit_project_idx
Create Date: 2026-12-15
"""
from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision: str = "0108_sanitizer_revoke"
down_revision: str | None = "0104_audit_project_idx"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DELETE FROM agent_tool_grants WHERE agent_code = 'sanitizer'")


def downgrade() -> None:
    grants = sa.table("agent_tool_grants", sa.column("agent_code", sa.String), sa.column("tool_code", sa.String),
                      sa.column("granted_by", sa.String), sa.column("granted_at", sa.DateTime(timezone=True)))
    op.bulk_insert(grants, [{"agent_code": "sanitizer", "tool_code": "kb.stage_write", "granted_by": "migration:0006",
                             "granted_at": datetime.now(timezone.utc)}])
