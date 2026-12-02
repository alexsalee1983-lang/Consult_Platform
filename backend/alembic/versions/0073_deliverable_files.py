"""五期 A61：多文件交付件的“本次文件清单”（docs/交付链人机分工与页面.md 第六节 5、附录）。

- deliverable_files：一行一份文件（基线预填或定制增加），记层级、文件名、新建 / 修订 / 保留、出不出及平台说明、
  公司母版、起草状态和对应章节号；只有配置与状态，不存正文。规则见 app/project/multifile.py。

Revision ID: 0073_deliverable_files
Revises: 0066_solution_policy
Create Date: 2026-12-01
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0073_deliverable_files"
down_revision: str | None = "0066_solution_policy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "deliverable_files",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("deliverable_code", sa.String(8), nullable=False),
        sa.Column("component_id", sa.String(16), nullable=False),
        sa.Column("file_key", sa.String(32), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("tier", sa.String(16), nullable=False),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("action", sa.String(8), nullable=False),
        sa.Column("included", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("master", sa.String(64), nullable=False),
        sa.Column("customization_id", sa.Integer(), sa.ForeignKey("customizations.id"), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("section_seq", sa.Integer(), nullable=True),
        sa.Column("meta", sa.JSON(), nullable=False),
        sa.Column("error", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "deliverable_code", "file_key", name="uq_deliverable_file"),
    )
    op.create_index("ix_deliverable_files_project_id", "deliverable_files", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_deliverable_files_project_id", table_name="deliverable_files")
    op.drop_table("deliverable_files")
