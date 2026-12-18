"""六期 v3.5 5.15（#1585）：现场调研三条后端——访谈场次执行态、访谈速记列、要点表、追问清单、取证矩阵人改格子。

meetings 加 dept / role_layer / seq / lead / scribe / day / started_at / wrapped_by / wrapped_at（场次执行态；
kind 增 interview / observe / tech，status 增 planned / live / wrap_pending / points_pending / confirmed / cancelled，均为字符串扩值无 DDL）；
meeting_items 加 kind / checkpoint / checkpoint_by / lead_name / to_dept / seq / rev / recorded_by / committed_at；
新建 research_points（要点）、research_asks（追问清单）、research_cells（取证矩阵人改格子）。规则只在 app/project/research.py。
迁移号 0112：接 main 的头 0111_meeting_reflow。

Revision ID: 0112_onsite_research
Revises: 0111_meeting_reflow
Create Date: 2026-12-17
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0112_onsite_research"
down_revision: str | None = "0111_meeting_reflow"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MEETING_COLS = ("wrapped_at", "wrapped_by", "started_at", "day", "scribe", "lead", "seq", "role_layer", "dept")
_ITEM_COLS = ("committed_at", "recorded_by", "rev", "seq", "to_dept", "lead_name", "checkpoint_by", "checkpoint", "kind")


def upgrade() -> None:
    with op.batch_alter_table("meetings") as b:
        b.add_column(sa.Column("dept", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("role_layer", sa.String(32), nullable=False, server_default=""))
        b.add_column(sa.Column("seq", sa.Integer(), nullable=False, server_default="0"))
        b.add_column(sa.Column("lead", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("scribe", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("day", sa.Date(), nullable=True))
        b.add_column(sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column("wrapped_by", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("wrapped_at", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("meeting_items") as b:
        b.add_column(sa.Column("kind", sa.String(8), nullable=False, server_default=""))
        b.add_column(sa.Column("checkpoint", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("checkpoint_by", sa.String(8), nullable=False, server_default=""))
        b.add_column(sa.Column("lead_name", sa.String(120), nullable=False, server_default=""))
        b.add_column(sa.Column("to_dept", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("seq", sa.Integer(), nullable=False, server_default="0"))
        b.add_column(sa.Column("rev", sa.Integer(), nullable=False, server_default="0"))
        b.add_column(sa.Column("recorded_by", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "research_points",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("code", sa.String(24), nullable=False),
        sa.Column("statement", sa.String(200), nullable=False),
        sa.Column("checkpoint", sa.String(64), nullable=False, server_default=""),
        sa.Column("dept", sa.String(64), nullable=False, server_default=""),
        sa.Column("role_layer", sa.String(32), nullable=False, server_default=""),
        sa.Column("kind", sa.String(8), nullable=False, server_default="fact"),
        sa.Column("evidence_state", sa.String(12), nullable=False, server_default="said"),
        sa.Column("lead_names", sa.JSON(), nullable=False),
        sa.Column("source_items", sa.JSON(), nullable=False),
        sa.Column("sessions", sa.JSON(), nullable=False),
        sa.Column("conflict_with", sa.JSON(), nullable=False),
        sa.Column("merged_into", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="draft"),
        sa.Column("rev", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("agent_made", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("confirmed_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "code", name="uq_research_points_code"),
    )
    op.create_table(
        "research_asks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("code", sa.String(16), nullable=False),
        sa.Column("checkpoint", sa.String(64), nullable=False, server_default=""),
        sa.Column("dept", sa.String(64), nullable=False, server_default=""),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("text", sa.String(300), nullable=False, server_default=""),
        sa.Column("origin", sa.String(12), nullable=False),
        sa.Column("origin_ref", sa.String(32), nullable=False, server_default=""),
        sa.Column("target_meeting_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="open"),
        sa.Column("reason", sa.String(200), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("project_id", "code", name="uq_research_asks_code"),
    )
    op.create_table(
        "research_cells",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("checkpoint", sa.String(64), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("note", sa.String(200), nullable=False, server_default=""),
        sa.Column("set_by", sa.String(64), nullable=False),
        sa.Column("set_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "checkpoint", "source", name="uq_research_cells_cell"),
    )


def downgrade() -> None:
    op.drop_table("research_cells")
    op.drop_table("research_asks")
    op.drop_table("research_points")
    with op.batch_alter_table("meeting_items") as b:
        for c in _ITEM_COLS:
            b.drop_column(c)
    with op.batch_alter_table("meetings") as b:
        for c in _MEETING_COLS:
            b.drop_column(c)
