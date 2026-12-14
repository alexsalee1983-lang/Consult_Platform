"""六期 A199（#1443）：要点卡保存修订号 contract_cards.rev（默认 0），并发保存带 base_rev，不一致返回 409。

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


def upgrade() -> None:
    with op.batch_alter_table("contract_cards") as batch:
        batch.add_column(sa.Column("rev", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("contract_cards") as batch:
        batch.drop_column("rev")
