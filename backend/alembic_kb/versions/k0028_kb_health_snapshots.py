"""六期 B56：知识健康每日快照 kb_health_snapshots（规则见 app/kb/health_snapshot.py）。

每天一行（snap_date 唯一）：每格三维值、颜色、最差维、红色级别、规则版本与近期可写率，只存数值和编号。

Revision ID: k0028_kb_health_snapshots
Revises: k0027_kb_gap_route
Create Date: 2026-12-04
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "k0028_kb_health_snapshots"
down_revision: str | None = "k0027_kb_gap_route"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "kb_health_snapshots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("snap_date", sa.Date(), nullable=False),
        sa.Column("rules_version", sa.String(16), nullable=False),
        sa.Column("ontology_version", sa.String(32), nullable=False),
        sa.Column("recent_days", sa.Integer(), nullable=False),
        sa.Column("domains", sa.JSON(), nullable=False),
        sa.Column("writable", sa.JSON(), nullable=False),
        sa.Column("cells", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("snap_date"),
    )


def downgrade() -> None:
    op.drop_table("kb_health_snapshots")
