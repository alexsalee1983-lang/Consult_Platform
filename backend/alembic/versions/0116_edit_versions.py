"""六期 #1780（总成 v3.5 附录 F.4）：条目级版本历史表 edit_versions（速记、调研要点）。

一行 = 某条目某一版（version 即改后的 rev）：谁、何时、来源（人 / Agent / 导入 / 会议 / 事实确认表）、可编辑字段快照；
409 冲突差异与“历史”抽屉都读它，“恢复到此版”新建一版不改历史。规则只在 app/project/edit_versions.py。
迁移号 0116：0115 已由 #1773（代理期）占用；down_revision 接 main 的头 0113_survey_q_edit，后合并方改链。

Revision ID: 0116_edit_versions
Revises: 0113_survey_q_edit
Create Date: 2026-12-20
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0116_edit_versions"
down_revision: str | None = "0113_survey_q_edit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "edit_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("obj_type", sa.String(16), nullable=False),
        sa.Column("obj_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("note", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("obj_type", "obj_id", "version", name="uq_edit_version"),
    )
    op.create_index("ix_edit_versions_project_id", "edit_versions", ["project_id"])
    op.create_index("ix_edit_versions_obj_id", "edit_versions", ["obj_id"])


def downgrade() -> None:
    op.drop_index("ix_edit_versions_obj_id", table_name="edit_versions")
    op.drop_index("ix_edit_versions_project_id", table_name="edit_versions")
    op.drop_table("edit_versions")
