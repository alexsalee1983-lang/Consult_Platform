"""六期 #1815（总成 6.5 链路 A 前半段、附录 F.10 AC-gap-03）：下发包登记表 kb_dispatch_packs。

每次导出下发包登记一行：包号 PK-0001、下发批次（ISO 周）、包含缺口、包内网址、状态（已下发 / 核对通过 / 整包拒收）、
回传批次哈希前缀。来源与采集页按包号逐行列出，缺口与补齐“去补”直达该下发包那一行。
回滚：删表（只由导出下发包与回传核对写，缺口表未动）。

Revision ID: k0034_kb_dispatch_packs
Revises: k0033_kb_ontology_views
Create Date: 2026-12-20
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "k0034_kb_dispatch_packs"
down_revision: str | None = "k0033_kb_ontology_views"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "kb_dispatch_packs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(16), nullable=False, unique=True),
        sa.Column("batch", sa.String(16), nullable=False),
        sa.Column("gap_ids", sa.JSON(), nullable=False),
        sa.Column("urls", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="dispatched"),
        sa.Column("return_batch", sa.String(64), nullable=False, server_default=""),
        sa.Column("problems", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("returned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_kb_dispatch_packs_batch", "kb_dispatch_packs", ["batch"])
    op.create_index("ix_kb_dispatch_packs_status", "kb_dispatch_packs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_kb_dispatch_packs_status", table_name="kb_dispatch_packs")
    op.drop_index("ix_kb_dispatch_packs_batch", table_name="kb_dispatch_packs")
    op.drop_table("kb_dispatch_packs")
