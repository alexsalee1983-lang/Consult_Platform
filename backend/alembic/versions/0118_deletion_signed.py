"""六期 #2046（v10 删除记录“客户签收”列）：删除申请记客户签收日 signed_on。

迁移号 0118：down_revision 接 0117_quiet_prefs（#1822）。
只记日期，不记签收人姓名或客户原文；规则只在 app/project/deletion.py。

Revision ID: 0118_deletion_signed
Revises: 0117_quiet_prefs
Create Date: 2026-12-23
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0118_deletion_signed"
down_revision: str | None = "0117_quiet_prefs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("project_deletions") as b:
        b.add_column(sa.Column("signed_on", sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("project_deletions") as b:
        b.drop_column("signed_on")
