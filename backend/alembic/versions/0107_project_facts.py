"""六期 工序 v2 5.1（#1499）：项目全景 project_facts + 修订表 project_fact_revisions；项目画像值迁入。

迁移号 0107：issue 未预分配，0105、0106 已分给 #1485、#1483，按序暂用 0107 并在 issue 告知统筹；统筹另分号时改名。
合同要点卡（contract_cards）保留为抽取快照，不迁；画像表 project_profile_values 保留一个版本（双写），之后另单删。
回滚：删两张新表（画像表未动，数据不丢）。

Revision ID: 0107_project_facts
Revises: 0104_audit_project_idx
Create Date: 2026-12-15
"""
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0107_project_facts"
down_revision: str | None = "0106_baseline_propose_tool"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 画像键 → 全景字段键（与 products/facts/catalog.yaml 的 from: profile:* 一致，迁移里写死以免随配置变动）
PROFILE_TO_FACT = {
    "existing_tools": "client.existing_tools", "approved_projects": "client.approved_projects",
    "core_systems": "client.core_systems", "timeline_known": "drivers.timeline_known",
    "audience": "stakeholders.audience", "budget": "constraints.budget",
    "headcount_cap": "constraints.headcount_cap", "avoid_topics": "expectations.avoid_topics",
    "risk_acceptance": "expectations.risk_acceptance",
}


def upgrade() -> None:
    facts = op.create_table(
        "project_facts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("dimension", sa.String(20), nullable=False),
        sa.Column("key", sa.String(60), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("source_type", sa.String(16), nullable=False),
        sa.Column("source_ref", sa.String(200), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "key", name="uq_project_fact_key"),
    )
    op.create_index("ix_project_facts_project_id", "project_facts", ["project_id"])
    revs = op.create_table(
        "project_fact_revisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("key", sa.String(60), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("old_hash", sa.String(64), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("source_type", sa.String(16), nullable=False),
        sa.Column("source_ref", sa.String(200), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_project_fact_revisions_project_id", "project_fact_revisions", ["project_id"])

    conn = op.get_bind()
    prof = sa.table("project_profile_values", sa.column("project_id", sa.Integer()), sa.column("key", sa.String()),
                    sa.column("value", sa.Text()), sa.column("updated_by", sa.String()),
                    sa.column("updated_at", sa.DateTime(timezone=True)))
    rows = conn.execute(sa.select(prof.c.project_id, prof.c.key, prof.c.value, prof.c.updated_by, prof.c.updated_at))
    now = datetime.now(UTC)
    fact_rows, rev_rows = [], []
    for pid, key, value, by, at in rows:
        fkey = PROFILE_TO_FACT.get(key)
        if fkey is None or not (value or "").strip():
            continue
        common = {"project_id": pid, "key": fkey, "value": value, "status": "confirmed",
                  "source_type": "consultant", "source_ref": "项目画像迁入"}
        fact_rows.append({**common, "dimension": fkey.split(".")[0], "revision": 1, "active": True,
                          "updated_by": by or "", "updated_at": at or now})
        rev_rows.append({**common, "revision": 1, "old_hash": "", "actor": by or "", "created_at": at or now})
    if fact_rows:
        op.bulk_insert(facts, fact_rows)
        op.bulk_insert(revs, rev_rows)


def downgrade() -> None:
    op.drop_index("ix_project_fact_revisions_project_id", table_name="project_fact_revisions")
    op.drop_table("project_fact_revisions")
    op.drop_index("ix_project_facts_project_id", table_name="project_facts")
    op.drop_table("project_facts")
