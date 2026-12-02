"""五期 A67：卡片上限与抽检（docs/交付链人机分工与页面.md 第七节 5）。

- confirmations.spot_check：抽检状态（空 / pending 待抽检 / passed 通过 / failed 不通过退回人工）。
  超上限按推荐自动处理的卡（resolved_by=platform）按比例抽中记 pending；某类推翻率高时照常出的卡也记 pending，
  人处理后按是否照推荐记 passed / failed。规则见 app/project/card_cap.py。

Revision ID: 0068_card_spot_check
Revises: 0067_project_profile
Create Date: 2026-12-02
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0068_card_spot_check"
down_revision: str | None = "0067_project_profile"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("confirmations", sa.Column("spot_check", sa.String(8), server_default="", nullable=False))


def downgrade() -> None:
    op.drop_column("confirmations", "spot_check")
