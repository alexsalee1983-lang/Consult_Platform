"""六期 #922：投料加“我觉得可以推荐为黄金样例”勾选 golden_hint（默认否）。

决定 10、A96、B61：投料箱可选勾；只作参考，黄金样例由签署终版且客户验收后自动提名，专家认可。
回滚：删列。

Revision ID: k0030_kb_upload_golden_hint
Revises: k0029_kb_industry_ref
Create Date: 2026-12-07
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "k0030_kb_upload_golden_hint"
down_revision: str | None = "k0029_kb_industry_ref"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("kb_uploads") as batch:
        batch.add_column(sa.Column("golden_hint", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("kb_uploads") as batch:
        batch.drop_column("golden_hint")
