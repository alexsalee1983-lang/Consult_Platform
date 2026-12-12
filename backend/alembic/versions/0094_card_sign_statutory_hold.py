"""六期 #1237 G2 第 6、8 条：摘要卡客户签字单编号、交付件法定须保留工作底稿标注。

- summary_cards.client_sign_ref：客户对接人签字的摘要卡审签单编号（纸质原件由项目经理留存），老数据为空。
- deliverables.statutory_hold / statutory_basis / statutory_hold_by：经标注的法定须保留工作底稿，
  删除时保留交付件及章节版本（继续按保密义务保护），兑现告知模板第 X.3.4 条。

迁移号 0094：开工时 main 头 0093；登记在 docs/总体规划.md 六期已用迁移号。

Revision ID: 0094_card_sign_statutory_hold
Revises: 0093_client_requests
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0094_card_sign_statutory_hold"
down_revision: str | None = "0093_client_requests"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("summary_cards") as b:
        b.add_column(sa.Column("client_sign_ref", sa.String(64), nullable=False, server_default=""))
    with op.batch_alter_table("deliverables") as b:
        b.add_column(sa.Column("statutory_hold", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("statutory_basis", sa.String(200), nullable=False, server_default=""))
        b.add_column(sa.Column("statutory_hold_by", sa.String(64), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("deliverables") as b:
        for c in ("statutory_hold_by", "statutory_basis", "statutory_hold"):
            b.drop_column(c)
    with op.batch_alter_table("summary_cards") as b:
        b.drop_column("client_sign_ref")
