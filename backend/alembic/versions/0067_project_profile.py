"""五期 A56：项目画像与“只有你知道的”（project_profile_values）。

字段由产品配置 inputs.ask 声明；立项与 D1 一次收齐，D5、D7、D8 起草时自动带入。一项一行，(project_id, key) 唯一。

Revision ID: 0067_project_profile
Revises: 0073_deliverable_files
Create Date: 2026-12-01
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0067_project_profile"
down_revision: str | None = "0073_deliverable_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "project_profile_values",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("key", sa.String(40), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "key", name="uq_project_profile_key"),
    )
    op.create_index("ix_project_profile_values_project_id", "project_profile_values", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_project_profile_values_project_id", table_name="project_profile_values")
    op.drop_table("project_profile_values")
