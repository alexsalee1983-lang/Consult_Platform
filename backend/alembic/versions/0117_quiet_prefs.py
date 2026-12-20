"""六期 #1822（总成附录 F.6）：通知勿扰时段与周末设置存到 users 表，换设备、换浏览器一致。

迁移号 0117：0116 已由 #1780（条目级 rev）占用；down_revision 接 main 的头 0115_proxy_periods，后合并方改链。
勿扰时段为北京时间 HH:MM，起止相同表示不设时段；规则只在 app/project/notifications.py。

Revision ID: 0117_quiet_prefs
Revises: 0115_proxy_periods
Create Date: 2026-12-20
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0117_quiet_prefs"
down_revision: str | None = "0115_proxy_periods"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("quiet_from", sa.String(5), nullable=False, server_default="20:00"))
        b.add_column(sa.Column("quiet_to", sa.String(5), nullable=False, server_default="08:00"))
        b.add_column(sa.Column("quiet_weekend", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.drop_column("quiet_weekend")
        b.drop_column("quiet_to")
        b.drop_column("quiet_from")
