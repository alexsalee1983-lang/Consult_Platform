"""六期 #1237 G2：客户要求与安全事件通知台账 client_requests（兑现告知模板第八节、附件二第七节、第 X.2 条）。

迁移号 0093：开工时 main 头 0092，open PR 均未用迁移；登记在 docs/总体规划.md 六期已用迁移号一行。

Revision ID: 0093_client_requests
Revises: 0092_change_register
Create Date: 2026-12-11
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0093_client_requests"
down_revision: str | None = "0092_change_register"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "client_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_by", sa.String(64), nullable=False),
        sa.Column("done_ref", sa.String(64), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_client_requests_project_id", "client_requests", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_client_requests_project_id", table_name="client_requests")
    op.drop_table("client_requests")
