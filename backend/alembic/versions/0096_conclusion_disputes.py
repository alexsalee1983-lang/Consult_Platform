"""六期 #1149 D15：结论异议表 conclusion_disputes（54-v4 交付管理 › 异常处理 › 记录结论异议）。

迁移号 0096 由统筹预留（issue #1149 评论，12-10）；down_revision 写当时 main 的头，后合并的一方改链。

Revision ID: 0096_conclusion_disputes
Revises: 0092_change_register
Create Date: 2026-12-10
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0096_conclusion_disputes"
down_revision: str | None = "0092_change_register"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conclusion_disputes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("conclusion", sa.String(200), nullable=False),
        sa.Column("client_view", sa.Text(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("outcome", sa.String(8), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_conclusion_disputes_project_id", "conclusion_disputes", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_conclusion_disputes_project_id", table_name="conclusion_disputes")
    op.drop_table("conclusion_disputes")
