"""六期 A227（#1526）：变更登记册去人日——change_orders 加工期影响（天）与交付件增减。

人日列（days）保留不删（#1493 人日下线另行处理），新登记不再写。
Revision ID: 0110_change_ledger
Revises: 0107_p6_suggest_tools
Create Date: 2026-12-16
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0110_change_ledger"
down_revision: str | None = "0107_p6_suggest_tools"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("change_orders") as b:
        b.add_column(sa.Column("duration_days", sa.Integer(), nullable=True))
        b.add_column(sa.Column("deliverables_delta", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("change_orders") as b:
        b.drop_column("deliverables_delta")
        b.drop_column("duration_days")
