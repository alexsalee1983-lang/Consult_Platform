"""六期 A246（#1603）：评审 PPT 工作台——幻灯人工改字与批注表 review_slides。

规则只在 app/project/review_deck.py。迁移号 0114：0113 已由 #A241（feat/p6-a241-q-edit）占用；
down_revision 接 main 的头 0112_onsite_research，A241 先合时由后合并的一方改链。

Revision ID: 0114_review_slides
Revises: 0112_onsite_research
Create Date: 2026-12-17
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0114_review_slides"
down_revision: str | None = "0112_onsite_research"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "review_slides",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("slide_key", sa.String(16), nullable=False),
        sa.Column("edited", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("title", sa.String(100), nullable=False, server_default=""),
        sa.Column("points", sa.JSON(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("base_sha", sa.String(64), nullable=False, server_default=""),
        sa.Column("edited_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("comments", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "slide_key", name="uq_review_slide"),
    )
    op.create_index("ix_review_slides_project_id", "review_slides", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_review_slides_project_id", table_name="review_slides")
    op.drop_table("review_slides")
