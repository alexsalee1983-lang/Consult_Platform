"""四期 A38：结项复盘节点与两步提交（docs/交付链输入输出方案.md 8.3）。

- projects.retro_state：'' 未做 / submitted 已提交知识中心 / skipped 本项目无可沉淀；未做时不能登记验收（结项）；
- projects.retro_reason：“本项目无可沉淀”的理由（不写客户名称，计入跳过率）；
- projects.retro_previewed_at：预览去标识结果的时间，预览后才可提交；
- projects.retro_at / retro_by：提交或跳过的时间与项目经理（确认去标识担责）；
- projects.retro_upload_id：提交时的知识投料编号（知识区分库，不建外键）。

Revision ID: 0063_project_retro
Revises: 0060_delivery_loops
Create Date: 2026-11-28
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0063_project_retro"
down_revision: str | None = "0060_delivery_loops"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as b:
        b.add_column(sa.Column("retro_state", sa.String(16), server_default="", nullable=False))
        b.add_column(sa.Column("retro_reason", sa.String(200), server_default="", nullable=False))
        b.add_column(sa.Column("retro_previewed_at", sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column("retro_at", sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column("retro_by", sa.String(64), server_default="", nullable=False))
        b.add_column(sa.Column("retro_upload_id", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("projects") as b:
        for col in ("retro_upload_id", "retro_by", "retro_at", "retro_previewed_at", "retro_reason", "retro_state"):
            b.drop_column(col)
