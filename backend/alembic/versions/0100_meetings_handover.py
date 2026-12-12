"""issue 1363 组 4：交付设置客户会议表（client_meeting_plans）、团队转交（handovers）。

迁移号 0100：线3 12-12 在 #1363 评论登记（远端分支已用到 0099）；down_revision 写当前 main 头，谁后合并谁改 down_revision 保持单头。

Revision ID: 0100_meetings_handover
Revises: 0094_card_sign_statutory_hold
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0100_meetings_handover"
down_revision: str | None = "0094_card_sign_statutory_hold"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "client_meeting_plans",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column("arrangement", sa.String(16), nullable=False),
        sa.Column("merged_into", sa.String(32), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=True),
        sa.Column("reason", sa.String(200), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "name"),
    )
    op.create_index("ix_client_meeting_plans_project_id", "client_meeting_plans", ["project_id"])
    op.create_table(
        "handovers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("from_user", sa.String(64), nullable=False),
        sa.Column("to_user", sa.String(64), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("todos", sa.Integer(), nullable=False),
        sa.Column("deliverables", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_handovers_project_id", "handovers", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_handovers_project_id", table_name="handovers")
    op.drop_table("handovers")
    op.drop_index("ix_client_meeting_plans_project_id", table_name="client_meeting_plans")
    op.drop_table("client_meeting_plans")
