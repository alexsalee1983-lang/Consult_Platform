"""六期 B49：当下一问（ask_now_questions）与萃取访谈（extraction_interviews）。

迁移号原占 0086（issue #884），合 main 时改为 0089 接 A106 的 0088_interview_schedules。

Revision ID: 0089_ask_now_interview
Revises: 0088_interview_schedules
Create Date: 2026-12-06
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0089_ask_now_interview"
down_revision: str | None = "0088_interview_schedules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ask_now_questions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("product", sa.String(16), server_default="", nullable=False),
        sa.Column("topic", sa.String(64), server_default="", nullable=False),
        sa.Column("section", sa.String(32), server_default="", nullable=False),
        sa.Column("question", sa.String(200), nullable=False),
        sa.Column("options", sa.JSON(), nullable=False),
        sa.Column("choice", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(12), server_default="asked", nullable=False, index=True),
        sa.Column("extraction_id", sa.Integer(), sa.ForeignKey("extraction_questions.id"), nullable=True,
                  index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "extraction_interviews",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product", sa.String(16), nullable=False, index=True),
        sa.Column("month", sa.String(7), nullable=False, index=True),
        sa.Column("gap_id", sa.Integer(), nullable=True),
        sa.Column("topic", sa.String(200), nullable=False),
        sa.Column("interviewee", sa.String(64), nullable=False, index=True),
        sa.Column("expert", sa.String(64), nullable=False, index=True),
        sa.Column("outline", sa.Text(), server_default="", nullable=False),
        sa.Column("outline_by", sa.String(16), server_default="", nullable=False),
        sa.Column("scheduled_on", sa.Date(), nullable=True),
        sa.Column("transcript", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.String(12), server_default="scheduled", nullable=False, index=True),
        sa.Column("upload_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("extraction_interviews")
    op.drop_table("ask_now_questions")
