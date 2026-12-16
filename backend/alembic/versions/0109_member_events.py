"""六期 A225（#1524）：我方成员事件表 member_events（加入 / 离开 / 换角色 / 转交），并入项目动态时间线。

由成员维护与转交确认写入；属项目区数据，随项目删除（app/project/deletion.py）。
迁移号：0107、0108 已被未合并的 #1545/#1550、#1546 占用，本单暂用 0109，合并时后合并的一方改链。
回滚：删表。

Revision ID: 0109_member_events
Revises: 0106_baseline_propose_tool
Create Date: 2026-12-16
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0109_member_events"
down_revision: str | None = "0106_baseline_propose_tool"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "member_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("from_role", sa.String(16), nullable=False),
        sa.Column("to_role", sa.String(16), nullable=False),
        sa.Column("to_user", sa.String(64), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_member_events_project_at", "member_events", ["project_id", "at"])


def downgrade() -> None:
    op.drop_index("ix_member_events_project_at", table_name="member_events")
    op.drop_table("member_events")
