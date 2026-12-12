"""issue 1229 ③④：人日（manday_entries）、计划版本（plan_versions）、D4/D5 约定签回日期与拒签（gate_signoffs）。

迁移号 0095：统筹 12-12 在 #1229 评论分配；0093（#1256）已合入 main；0094（#1237）在别的分支，谁后合并谁改 down_revision 保持单头。

Revision ID: 0095_plan_mandays
Revises: 0093_client_requests
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0095_plan_mandays"
down_revision: str | None = "0093_client_requests"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "manday_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("week", sa.Date(), nullable=False),
        sa.Column("estimated", sa.Float(), nullable=False),
        sa.Column("confirmed", sa.Float(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "username", "week"),
    )
    op.create_index("ix_manday_entries_project_id", "manday_entries", ["project_id"])
    op.create_table(
        "plan_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("summary", sa.String(200), nullable=False),
        sa.Column("shift_days", sa.Integer(), nullable=False),
        sa.Column("end_shift_days", sa.Integer(), nullable=False),
        sa.Column("client_meeting", sa.Boolean(), nullable=False),
        sa.Column("over_contract", sa.Boolean(), nullable=False),
        sa.Column("change_order_id", sa.Integer(), nullable=True),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_plan_versions_project_id", "plan_versions", ["project_id"])
    op.create_table(
        "gate_signoffs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("deliverable_code", sa.String(8), nullable=False),
        sa.Column("due", sa.Date(), nullable=True),
        sa.Column("refused", sa.Boolean(), nullable=False),
        sa.Column("route", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("change_order_id", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "deliverable_code"),
    )
    op.create_index("ix_gate_signoffs_project_id", "gate_signoffs", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_gate_signoffs_project_id", "gate_signoffs")
    op.drop_table("gate_signoffs")
    op.drop_index("ix_plan_versions_project_id", "plan_versions")
    op.drop_table("plan_versions")
    op.drop_index("ix_manday_entries_project_id", "manday_entries")
    op.drop_table("manday_entries")
