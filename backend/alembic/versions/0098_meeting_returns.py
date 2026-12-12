"""issue 1342：会后固定回流材料已回流登记（meeting_returns）、“请您确认”会上 / 会后打标（confirm_where）。

迁移号 0098：统筹在 issue 1342 评论预分配（0096=#1354、0097=#1355 在别的分支）；谁后合并谁改 down_revision 保持单头。

Revision ID: 0098_meeting_returns
Revises: 0094_card_sign_statutory_hold
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0098_meeting_returns"
down_revision: str | None = "0094_card_sign_statutory_hold"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "meeting_returns",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("meeting_id", sa.Integer(), sa.ForeignKey("meetings.id"), nullable=False),
        sa.Column("key", sa.String(32), nullable=False),
        sa.Column("returned_by", sa.String(64), nullable=False),
        sa.Column("returned_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("meeting_id", "key"),
    )
    op.create_index("ix_meeting_returns_meeting_id", "meeting_returns", ["meeting_id"])
    op.create_table(
        "confirm_where",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("key", sa.String(32), nullable=False),
        sa.Column("where", sa.String(8), nullable=False),
        sa.Column("set_by", sa.String(64), nullable=False),
        sa.Column("set_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "kind", "key"),
    )
    op.create_index("ix_confirm_where_project_id", "confirm_where", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_confirm_where_project_id", table_name="confirm_where")
    op.drop_table("confirm_where")
    op.drop_index("ix_meeting_returns_meeting_id", table_name="meeting_returns")
    op.drop_table("meeting_returns")
