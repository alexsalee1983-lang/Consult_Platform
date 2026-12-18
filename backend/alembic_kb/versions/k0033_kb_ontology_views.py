"""六期 O2（#1584，总成 v3.5 6.9、6.0 第 2 条）：本体视角、条目关系、检查点下两类节点。

- kb_frameworks.view_kind：所属视角（依据 / 能力），已有框架全部归“依据”视角；basis：是否依据（ISO 27001、CSF 为方法参考，置假）。
- kb_control_mappings.verified_on：映射核对日期；依据换版时映射 status 降“待复核”（controls.supersede_framework）。
- kb_item_relations：条目之间 实施 / 佐证 / 细化 / 取代；已有 kb_versions.ref_replaces（现行版本）迁入“取代”，
  能按文号对上库内条目的填 to_item_id，对不上的只留 to_ref 文本。ref_replaces 列保留（依据生命周期仍读它）。
- kb_checkpoint_nodes：检查点下的评分标准（rubric，1～5 级判据）与证据项（evidence，可接受来源、有效期），带版本。
回滚：删两表、删三列（关系与节点只由本迁移和本体导入写，ref_replaces 原值未动）。

Revision ID: k0033_kb_ontology_views
Revises: k0032_kb_version_rev
Create Date: 2026-12-17
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "k0033_kb_ontology_views"
down_revision: str | None = "k0032_kb_version_rev"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

METHOD_REFS = ("ISO27001", "CSF")


def upgrade() -> None:
    with op.batch_alter_table("kb_frameworks") as b:
        b.add_column(sa.Column("view_kind", sa.String(12), nullable=False, server_default="依据"))
        b.add_column(sa.Column("basis", sa.Boolean(), nullable=False, server_default=sa.true()))
    fw = sa.table("kb_frameworks", sa.column("code", sa.String()), sa.column("basis", sa.Boolean()))
    op.execute(fw.update().where(fw.c.code.in_(METHOD_REFS)).values(basis=False))
    with op.batch_alter_table("kb_control_mappings") as b:
        b.add_column(sa.Column("verified_on", sa.Date(), nullable=True))
    op.create_table(
        "kb_item_relations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("from_item_id", sa.Integer(), sa.ForeignKey("kb_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("relation", sa.String(8), nullable=False),
        sa.Column("to_item_id", sa.Integer(), sa.ForeignKey("kb_items.id", ondelete="CASCADE"), nullable=True),
        sa.Column("to_ref", sa.String(200), nullable=False, server_default=""),
        sa.Column("source", sa.String(12), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("from_item_id", "relation", "to_item_id", "to_ref", name="uq_kb_item_relations_key"),
    )
    op.create_index("ix_kb_item_relations_from_item_id", "kb_item_relations", ["from_item_id"])
    op.create_index("ix_kb_item_relations_to_item_id", "kb_item_relations", ["to_item_id"])
    _move_ref_replaces()
    op.create_table(
        "kb_checkpoint_nodes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("checkpoint_id", sa.Integer(), sa.ForeignKey("kb_control_checkpoints.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("title", sa.String(200), nullable=False, server_default=""),
        sa.Column("levels", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("accepted_sources", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("validity_months", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="draft"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("checkpoint_id", "code", "version", name="uq_kb_checkpoint_nodes_key"),
    )
    op.create_index("ix_kb_checkpoint_nodes_checkpoint_id", "kb_checkpoint_nodes", ["checkpoint_id"])


def _move_ref_replaces() -> None:
    """现行版本的 ref_replaces 迁入“取代”；能按文号（ref_code）对上库内现行条目的填 to_item_id。"""
    conn = op.get_bind()
    cols = {c["name"] for c in sa.inspect(conn).get_columns("kb_versions")}
    if "ref_replaces" not in cols:
        return
    items = sa.table("kb_items", sa.column("id", sa.Integer()), sa.column("current_version_id", sa.Integer()))
    vers = sa.table("kb_versions", sa.column("id", sa.Integer()), sa.column("ref_replaces", sa.String()),
                    sa.column("ref_code", sa.String()))
    code = vers.c.ref_code if "ref_code" in cols else sa.literal("")
    rows = conn.execute(sa.select(items.c.id, vers.c.ref_replaces, code)
                        .select_from(items.join(vers, vers.c.id == items.c.current_version_id))).all()
    by_code: dict[str, int] = {}
    for item_id, _, code in sorted(rows):
        if code:
            by_code.setdefault(str(code), item_id)
    rel = sa.table("kb_item_relations", sa.column("from_item_id", sa.Integer()), sa.column("relation", sa.String()),
                   sa.column("to_item_id", sa.Integer()), sa.column("to_ref", sa.String()),
                   sa.column("source", sa.String()))
    data = [{"from_item_id": item_id, "relation": "取代", "to_ref": repl, "source": "migrated",
             "to_item_id": by_code.get(repl) if by_code.get(repl) != item_id else None}
            for item_id, repl, _ in sorted(rows) if repl]
    if data:
        op.bulk_insert(rel, data)


def downgrade() -> None:
    op.drop_index("ix_kb_checkpoint_nodes_checkpoint_id", table_name="kb_checkpoint_nodes")
    op.drop_table("kb_checkpoint_nodes")
    op.drop_index("ix_kb_item_relations_to_item_id", table_name="kb_item_relations")
    op.drop_index("ix_kb_item_relations_from_item_id", table_name="kb_item_relations")
    op.drop_table("kb_item_relations")
    with op.batch_alter_table("kb_control_mappings") as b:
        b.drop_column("verified_on")
    with op.batch_alter_table("kb_frameworks") as b:
        b.drop_column("basis")
        b.drop_column("view_kind")
