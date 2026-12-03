"""五期 A69：D4、D5 客户确认记录（docs/交付链人机分工与页面.md 第七节 8）。

- client_acks：一行一条客户确认记录（交付件编号、来源 email / minutes / card、确认人角色、确认日期、确认范围、
  一般档原件对象键与摘要哈希，严格档只记摘要卡编号）。规则见 app/project/client_ack.py。

Revision ID: 0071_client_acks
Revises: 0079_retire_c6_second
Create Date: 2026-12-02
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0071_client_acks"
down_revision: str | None = "0079_retire_c6_second"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "client_acks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("deliverable_code", sa.String(8), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("confirmed_on", sa.Date(), nullable=False),
        sa.Column("scope", sa.String(200), nullable=False),
        sa.Column("object_key", sa.String(200), nullable=False),
        sa.Column("card_code", sa.String(16), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_client_acks_project_id", "client_acks", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_client_acks_project_id", table_name="client_acks")
    op.drop_table("client_acks")
