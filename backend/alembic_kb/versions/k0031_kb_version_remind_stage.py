"""六期 #1234 K2 ③b：知识待审版本超期提醒阶段落库 kb_versions.remind_stage（默认 0）。

0 未到 / 1 已 3 个工作日未处理 / 2 已 7 天未处理升级咨询业务负责人；worker 按提交时间推进，参照确认卡提醒扫描。
回滚：删列（阶段可由提交时间重算）。

Revision ID: k0031_kb_version_remind_stage
Revises: k0030_kb_upload_golden_hint
Create Date: 2026-12-11
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "k0031_kb_version_remind_stage"
down_revision: str | None = "k0030_kb_upload_golden_hint"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("kb_versions") as batch:
        batch.add_column(sa.Column("remind_stage", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("kb_versions") as batch:
        batch.drop_column("remind_stage")
