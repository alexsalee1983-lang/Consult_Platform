"""六期 A199（#1443）：要点卡、D2 生成依据、访谈日程保存修订号 rev（默认 0），并发保存带 base_rev，不一致返回 409。

迁移号 0103：统筹 12-14 在 #1443 登记；暂接 0101，#1466（0102）合并后改接 0102。
回滚：删列（修订号只用于并发保护，不承载业务数据）。

Revision ID: 0103_edit_rev
Revises: 0101_client_side_format
Create Date: 2026-12-14
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0103_edit_rev"
down_revision: str | None = "0101_client_side_format"   # #1466（0102）合并后改接 0102_task_items
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_TABLES = ("d2_bases", "interview_schedules")   # 第二部分：生成依据、访谈日程


def upgrade() -> None:
    with op.batch_alter_table("contract_cards") as batch:
        batch.add_column(sa.Column("rev", sa.Integer(), nullable=False, server_default="0"))
    for t in _TABLES:
        with op.batch_alter_table(t) as batch:
            batch.add_column(sa.Column("rev", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    for t in (*_TABLES, "contract_cards"):
        with op.batch_alter_table(t) as batch:
            batch.drop_column("rev")
