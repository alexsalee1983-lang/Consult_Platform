"""六期 A105：⑥ 调研准备工作清单（问卷题与资料清单项）与人工改动候选记录。

survey_prep_items：按范围选出的题与资料项，存标准版题面、当前题面、Agent 改写待核对、预填、删除理由；
survey_prep_changes：人工改动（改、核对、加、删、恢复）只记动作、理由、长度与哈希，作为回知识中心的候选（B73）。
迁移号原占 0083（issue #810），与 main 的 0083_meetings 撞号，合并 main 时改为 0087。

Revision ID: 0087_survey_prep
Revises: 0085_material_receipts
Create Date: 2026-12-06
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0087_survey_prep"
down_revision: str | None = "0085_material_receipts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "survey_prep_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("control", sa.String(64), nullable=False, server_default=""),
        sa.Column("domain", sa.String(64), nullable=False, server_default=""),
        sa.Column("channel", sa.String(16), nullable=False, server_default=""),
        sa.Column("std_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("rewritten", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("prefill", sa.Text(), nullable=False, server_default=""),
        sa.Column("prefill_source", sa.String(64), nullable=False, server_default=""),
        sa.Column("delete_reason", sa.String(200), nullable=False, server_default=""),
        sa.Column("updated_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "kind", "code", name="uq_survey_prep_items_code"),
    )
    op.create_index("ix_survey_prep_items_project_id", "survey_prep_items", ["project_id"])
    op.create_table(
        "survey_prep_changes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("survey_prep_items.id"), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False, server_default=""),
        sa.Column("text_length", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("text_hash", sa.String(64), nullable=False, server_default=""),
        sa.Column("candidate", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_survey_prep_changes_project_id", "survey_prep_changes", ["project_id"])
    op.create_index("ix_survey_prep_changes_item_id", "survey_prep_changes", ["item_id"])


def downgrade() -> None:
    op.drop_table("survey_prep_changes")
    op.drop_table("survey_prep_items")
