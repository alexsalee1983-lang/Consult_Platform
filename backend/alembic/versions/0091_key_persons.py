"""六期 A167：客户关键人表 project_key_persons（#984，54-v4 设置 › 团队与转交）。

迁移号 0091 由统筹分配（issue #984 评论，12-09）；登记在 docs/总体规划.md 六期已用迁移号一行。

Revision ID: 0091_key_persons
Revises: 0089_ask_now_interview
Create Date: 2026-12-09
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0091_key_persons"
down_revision: str | None = "0089_ask_now_interview"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "project_key_persons",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("role", sa.String(64), nullable=False),
        sa.Column("contact", sa.String(64), nullable=False),
        sa.Column("signed", sa.Boolean(), nullable=False),
        sa.Column("signer", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("replaced_by", sa.Integer(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_project_key_persons_project_id", "project_key_persons", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_project_key_persons_project_id", table_name="project_key_persons")
    op.drop_table("project_key_persons")
