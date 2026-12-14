"""六期 A199（#1443）：知识草稿修订号 kb_versions.rev（默认 0），并发编辑带 base_rev，不一致返回 409。

回滚：删列（修订号只用于并发保护，不承载业务数据）。

Revision ID: k0032_kb_version_rev
Revises: k0031_kb_version_remind_stage
Create Date: 2026-12-14
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "k0032_kb_version_rev"
down_revision: str | None = "k0031_kb_version_remind_stage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("kb_versions") as batch:
        batch.add_column(sa.Column("rev", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("kb_versions") as batch:
        batch.drop_column("rev")
