"""五期 A73：变更单落库（change_orders），项目经理确认，涉及商务的补充协议签后转定制项。

Revision ID: 0069_change_orders
Revises: 0068_card_spot_check
Create Date: 2026-12-02
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0069_change_orders"
down_revision: str | None = "0068_card_spot_check"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "change_orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("request", sa.Text(), nullable=False),
        sa.Column("affects", sa.JSON(), nullable=False),
        sa.Column("weeks", sa.Integer(), nullable=True),
        sa.Column("commercial", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), server_default="draft", nullable=False),
        sa.Column("comment", sa.Text(), server_default="", nullable=False),
        sa.Column("customization_id", sa.Integer(), sa.ForeignKey("customizations.id"), nullable=True),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_by", sa.String(64), server_default="", nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("change_orders")
