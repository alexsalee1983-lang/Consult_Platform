"""六期 B68：行业参考层 + S4 来源（规则见 app/kb/industry_ref.py，等级常量在 app/kb/authority.py）。

- kb_sources：来源等级从三级拆成 S1～S4，厂商资料从 3 改为 4（S4 行业参考）；回滚改回 3。
- kb_items.source_code：行业参考条目挂的 S4 来源编号。
- kb_versions.marketing_score：营销识别分 0～100，空 = 未识别。
回滚：行业参考条目的知识类型清空（回到“通用”），两列删除。

Revision ID: k0029_kb_industry_ref
Revises: k0028_kb_health_snapshots
Create Date: 2026-12-06
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "k0029_kb_industry_ref"
down_revision: str | None = "k0028_kb_health_snapshots"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("kb_items") as b:
        b.add_column(sa.Column("source_code", sa.String(16), nullable=False, server_default=""))
        b.create_index("ix_kb_items_source_code", ["source_code"])
    with op.batch_alter_table("kb_versions") as b:
        b.add_column(sa.Column("marketing_score", sa.Integer(), nullable=True))
    op.execute("UPDATE kb_sources SET authority_level = 4 WHERE authority_kind IN ('厂商资料', '咨询公司资料')")


def downgrade() -> None:
    op.execute("UPDATE kb_sources SET authority_level = 3 WHERE authority_level = 4")
    op.execute("UPDATE kb_items SET knowledge_kind = '' WHERE knowledge_kind = 'industry'")
    conn = op.get_bind()
    views: list[str] = []
    if conn.dialect.name == "sqlite":   # SQLite 删列要重建表，先摘下引用 kb_items 的视图（同 k0025），建完再挂回
        views = [r[0] for r in conn.execute(sa.text(
            "SELECT sql FROM sqlite_master WHERE type = 'view' AND sql LIKE '%kb_items%'"))]
        op.execute("DROP VIEW IF EXISTS kb_v_item_facets")
    with op.batch_alter_table("kb_versions") as b:
        b.drop_column("marketing_score")
    with op.batch_alter_table("kb_items") as b:
        b.drop_index("ix_kb_items_source_code")
        b.drop_column("source_code")
    for sql in views:
        op.execute(sql)
