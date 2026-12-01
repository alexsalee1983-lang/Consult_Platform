"""五期 B45：公司知识缺口分流与行动计划——kb_gaps 加分流去向、派给谁、需要日期与提醒阶段。

kb_gaps 新列（规则见 app/kb/gap_plan.py）：
- route：分流去向 collect 自动获取 / draft Agent 起草出认可卡 / extract 萃取题 / solicit 征集卡 / project 等项目沉淀；
- routed_at：进入当前去向的时间（提醒、升级从这时起算）；
- assignee / passed：萃取题、征集卡派给谁；转给别人过的人（不再派给他）；
- need_by / demand：按即将开工、在做的同类项目倒推的需要日期和涉及项目数（排优先级用）；
- remind_stage：0 / 1 三个工作日未处理已提醒 / 2 七天未处理已升级知识管理员（不阻塞交付）。

Revision ID: k0027_kb_gap_route
Revises: k0024_kb_poison
Create Date: 2026-12-01
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "k0027_kb_gap_route"
down_revision: str | None = "k0024_kb_poison"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLS = ("passed", "remind_stage", "demand", "need_by", "assignee", "routed_at", "route")


def upgrade() -> None:
    with op.batch_alter_table("kb_gaps") as batch:
        batch.add_column(sa.Column("route", sa.String(12), nullable=False, server_default=""))
        batch.add_column(sa.Column("routed_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("assignee", sa.String(64), nullable=False, server_default=""))
        batch.add_column(sa.Column("need_by", sa.Date(), nullable=True))
        batch.add_column(sa.Column("demand", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("remind_stage", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("passed", sa.JSON(), nullable=True))
    op.create_index("ix_kb_gaps_assignee", "kb_gaps", ["assignee"])


def downgrade() -> None:
    op.drop_index("ix_kb_gaps_assignee", table_name="kb_gaps")
    with op.batch_alter_table("kb_gaps") as batch:
        for col in COLS:
            batch.drop_column(col)
