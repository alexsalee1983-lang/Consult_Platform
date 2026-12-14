"""六期 A195（#1439）：“我的任务”待办表 task_items 与表版本 task_table_versions。

迁移号 0102：线3 12-14 在 #1439 评论占号，接 0101。

Revision ID: 0102_task_items
Revises: 0101_client_side_format
Create Date: 2026-12-14
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0102_task_items"
down_revision: str | None = "0101_client_side_format"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("deps", sa.Text(), nullable=False),
        sa.Column("stamp", sa.String(40), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "source", name="uq_task_items_user_source"),
    )
    op.create_index("ix_task_items_user_id", "task_items", ["user_id"])
    op.create_table(
        "task_table_versions",
        sa.Column("name", sa.String(64), primary_key=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("task_table_versions")
    op.drop_index("ix_task_items_user_id", table_name="task_items")
    op.drop_table("task_items")
