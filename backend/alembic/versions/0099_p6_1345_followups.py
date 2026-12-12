"""issue 1345（#1336 后续）：驻场日报发项目组（project_notices）、合同要点卡逐项比对决定与锁定、资料不入库标记。

迁移号 0099：统筹 12-12 在 #1345 正文预分配；0096 / 0097 / 0098 在别的分支，谁后合并谁改 down_revision 保持单头。

Revision ID: 0099_p6_1345_followups
Revises: 0098_meeting_returns
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0099_p6_1345_followups"
down_revision: str | None = "0098_meeting_returns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "project_notices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("ref", sa.String(16), nullable=False),
        sa.Column("sent_by", sa.String(64), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recipients", sa.JSON(), nullable=False),
        sa.Column("read_by", sa.JSON(), nullable=False),
        sa.UniqueConstraint("project_id", "kind", "ref", name="uq_project_notice"),
    )
    with op.batch_alter_table("contract_cards") as b:
        b.add_column(sa.Column("decisions", sa.JSON(), nullable=True))
        b.add_column(sa.Column("locked_by", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("evidences") as b:
        b.add_column(sa.Column("excluded_by", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("excluded_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("evidences") as b:
        b.drop_column("excluded_at")
        b.drop_column("excluded_by")
    with op.batch_alter_table("contract_cards") as b:
        b.drop_column("locked_at")
        b.drop_column("locked_by")
        b.drop_column("decisions")
    op.drop_table("project_notices")
