"""#1339：结项复盘三问与团队补充（retro_answers）、后续机会（followup_opportunities）。归档包不建表（存项目区对象存储，随项目删除）。

迁移号 0096：统筹 12-12 在 #1339 / #1352 分配给线3。

Revision ID: 0096_retro_archive
Revises: 0095_plan_mandays
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0096_retro_archive"
down_revision: str | None = "0094_card_sign_statutory_hold"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "retro_answers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("question", sa.String(8), nullable=False),
        sa.Column("text", sa.String(500), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "username", "question"),
    )
    op.create_index("ix_retro_answers_project_id", "retro_answers", ["project_id"])
    op.create_table(
        "followup_opportunities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("scale", sa.String(50), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("handed_by", sa.String(64), nullable=False),
        sa.Column("handed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_followup_opportunities_project_id", "followup_opportunities", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_followup_opportunities_project_id", table_name="followup_opportunities")
    op.drop_table("followup_opportunities")
    op.drop_index("ix_retro_answers_project_id", table_name="retro_answers")
    op.drop_table("retro_answers")
