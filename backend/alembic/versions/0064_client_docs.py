"""四期 A42：客户意见 Word 批注导入、签字凭证只存状态、项目暂停 / 终止（docs/交付链输入输出方案.md 8.4）。

- projects.paused_on / pause_reason：项目暂停（冻结关口推进与提醒），恢复时清空；
- projects.terminate_kind：terminate 终止 / early_close 提前结项（原因仍写 terminate_reason）；
- client_sign_proofs：客户签字凭证（范围确认单、验收单签字页），只记已签状态、签字日期、页数、大小和摘要哈希，不存正文。

Revision ID: 0064_client_docs
Revises: 0061_contract_card
Create Date: 2026-11-29
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0064_client_docs"
down_revision: str | None = "0061_contract_card"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as b:
        b.add_column(sa.Column("paused_on", sa.Date(), nullable=True))
        b.add_column(sa.Column("pause_reason", sa.String(200), server_default="", nullable=False))
        b.add_column(sa.Column("terminate_kind", sa.String(16), server_default="", nullable=False))
    op.create_table(
        "client_sign_proofs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("signed_on", sa.Date(), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "sha256", name="uq_sign_proof_hash"),
    )


def downgrade() -> None:
    op.drop_table("client_sign_proofs")
    with op.batch_alter_table("projects") as b:
        b.drop_column("terminate_kind")
        b.drop_column("pause_reason")
        b.drop_column("paused_on")
