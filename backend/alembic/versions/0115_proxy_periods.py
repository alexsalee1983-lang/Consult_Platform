"""六期 #1767（总成附录 F.7）：代理期（请假代理）表 proxy_periods。

规则只在 app/core/proxy.py。迁移号 0115（登记于 docs/工作项编号.md A255）；down_revision 接 main 的头 0113_survey_q_edit。

Revision ID: 0115_proxy_periods
Revises: 0113_survey_q_edit
Create Date: 2026-12-20
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0115_proxy_periods"
down_revision: str | None = "0113_survey_q_edit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "proxy_periods",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("proxy_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("start_on", sa.Date(), nullable=False),
        sa.Column("end_on", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_proxy_periods_user_id"),
    )
    op.create_index("ix_proxy_periods_proxy_id", "proxy_periods", ["proxy_id"])


def downgrade() -> None:
    op.drop_index("ix_proxy_periods_proxy_id", table_name="proxy_periods")
    op.drop_table("proxy_periods")
