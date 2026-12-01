"""五期 A62：项目术语表与关键数字表（docs/交付链人机分工与页面.md 第七节 2）。

- project_terms：从 D1、D3 自动建的术语（部门、系统、简称）与关键数字（人数、金额、时限、数量），
  交付链起草时交给 Agent，签署前比对 D4～D8。规则见 app/project/consistency.py。

Revision ID: 0074_project_terms
Revises: 0073_deliverable_files
Create Date: 2026-12-01
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0074_project_terms"
down_revision: str | None = "0073_deliverable_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "project_terms",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("category", sa.String(8), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("value", sa.String(64), nullable=False),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("section_seq", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "kind", "name", name="uq_project_term"),
    )
    op.create_index("ix_project_terms_project_id", "project_terms", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_project_terms_project_id", table_name="project_terms")
    op.drop_table("project_terms")
