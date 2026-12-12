"""六期 #1353：客户关键人补“态度 / 关注”“上次接触”两列（54-v4 驾驶舱 ⑥ 表头）。

迁移号 0097：0096 已预留给 #1339（feat/p6-1149-gap1），本单用下一个（issue #1353 正文）；谁后合并谁改 down_revision 保持单头。

Revision ID: 0097_key_person_attitude
Revises: 0094_card_sign_statutory_hold
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0097_key_person_attitude"
down_revision: str | None = "0094_card_sign_statutory_hold"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("project_key_persons") as b:
        b.add_column(sa.Column("attitude", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("last_contact", sa.String(64), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("project_key_persons") as b:
        b.drop_column("last_contact")
        b.drop_column("attitude")
