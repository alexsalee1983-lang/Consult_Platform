"""六期 C3：个人设置（通知方式、每日汇总、默认首页）存在 users 表（#918，对应 #910 第 11 项）。

迁移号 0090：0089 已被 #886 占用，本单登记在 docs/总体规划.md 六期已用迁移号一行。

Revision ID: 0090_user_prefs
Revises: 0088_interview_schedules
Create Date: 2026-12-08
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0090_user_prefs"
down_revision: str | None = "0088_interview_schedules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("notify_mode", sa.String(16), nullable=False, server_default="urgent"))
        b.add_column(sa.Column("notify_digest", sa.Boolean(), nullable=False, server_default=sa.true()))
        b.add_column(sa.Column("home_page", sa.String(32), nullable=False, server_default="my-tasks"))


def downgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.drop_column("home_page")
        b.drop_column("notify_digest")
        b.drop_column("notify_mode")
