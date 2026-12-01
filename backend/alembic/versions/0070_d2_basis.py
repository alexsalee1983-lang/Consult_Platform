"""五期 A58：D2 调研包生成依据（重点深挖、不访谈范围、受访人），每项目一行。

D2 改为三件（资料清单、客户自评、现场访谈），D1 签署后由程序生成；生成依据是顾问唯一要填的东西。

Revision ID: 0070_d2_basis
Revises: 0073_deliverable_files
Create Date: 2026-12-01
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0070_d2_basis"
down_revision: str | None = "0073_deliverable_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "d2_bases",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False, unique=True),
        sa.Column("focus", sa.Text(), nullable=False),
        sa.Column("exclude", sa.Text(), nullable=False),
        sa.Column("interviewees", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("d2_bases")
