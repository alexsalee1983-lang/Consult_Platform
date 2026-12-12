"""issue 1372（#910 子单）：客户侧安排（client_side_tasks、client_prereads）与客户侧约定 / 对外格式（client_profiles）。

迁移号 0101：线3 12-12 在 #1372 评论登记，接 0100。

Revision ID: 0101_client_side_format
Revises: 0100_meetings_handover
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0101_client_side_format"
down_revision: str | None = "0100_meetings_handover"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "client_side_tasks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("dept", sa.String(32), nullable=False),
        sa.Column("week", sa.Date(), nullable=False),
        sa.Column("hours", sa.Float(), nullable=False),
        sa.Column("label", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_client_side_tasks_project_id", "client_side_tasks", ["project_id"])
    op.create_table(
        "client_prereads",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("meeting", sa.String(32), nullable=False),
        sa.Column("dept", sa.String(32), nullable=False),
        sa.Column("material", sa.String(200), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(200), nullable=False),
        sa.Column("attendees", sa.String(100), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "meeting", "dept"),
    )
    op.create_index("ix_client_prereads_project_id", "client_prereads", ["project_id"])
    op.create_table(
        "client_profiles",
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), primary_key=True),
        sa.Column("weekly_limit", sa.Float(), nullable=False),
        sa.Column("language", sa.String(16), nullable=False),
        sa.Column("co_sign", sa.String(64), nullable=False),
        sa.Column("term_map", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("client_profiles")
    op.drop_index("ix_client_prereads_project_id", table_name="client_prereads")
    op.drop_table("client_prereads")
    op.drop_index("ix_client_side_tasks_project_id", table_name="client_side_tasks")
    op.drop_table("client_side_tasks")
