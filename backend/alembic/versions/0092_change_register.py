"""六期 A125：变更登记册（#1091）——change_orders 加类型、来源页、人日影响、判定、范围基线版本。

迁移号 0092：issue #1091 开工评论登记（main 头 0091，远端分支未用）。

Revision ID: 0092_change_register
Revises: 0091_key_persons
Create Date: 2026-12-09
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0092_change_register"
down_revision: str | None = "0091_key_persons"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("change_orders") as b:
        b.add_column(sa.Column("kind", sa.String(16), nullable=False, server_default="scope"))
        b.add_column(sa.Column("origin", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("days", sa.Float(), nullable=True))
        b.add_column(sa.Column("verdict", sa.String(16), nullable=False, server_default=""))
        b.add_column(sa.Column("baseline", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("change_orders") as b:
        for c in ("baseline", "verdict", "days", "origin", "kind"):
            b.drop_column(c)
