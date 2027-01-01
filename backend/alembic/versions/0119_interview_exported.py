"""六期 #2433（v10 日程“客户确认”改期通知）：访谈日程记最近一次下载给客户确认时的版本与场次 exported。

迁移号 0119：down_revision 接 0118_deletion_signed（#2046）。
场次是项目区内容，随项目删除；审计照旧只记计数与哈希。规则只在 app/project/interview_plan.py。

Revision ID: 0119_interview_exported
Revises: 0118_deletion_signed
Create Date: 2026-12-29
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0119_interview_exported"
down_revision: str | None = "0118_deletion_signed"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("interview_schedules") as b:
        b.add_column(sa.Column("exported", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("interview_schedules") as b:
        b.drop_column("exported")
