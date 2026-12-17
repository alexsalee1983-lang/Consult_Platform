"""六期 A222（#1520）：会议条目速记标签与回流一键分发底座。

meeting_items 加 tag（速记标签，逗号分隔可多选，与 A～G 正交）、dest（去向）、dest_ref（去向目标：全景字段键 /
资料清单编号）、as_change（记为变更）、owner / due_on / done_at（行动项负责人、截止、完成）；
meetings 加 reflowed_by / reflowed_at（回流已提交，之后只能追加更正）。规则只在 app/project/meeting_reflow.py。
迁移号 0111：0109 已由 #1560 占用，0110 留给 #1550 改链；down_revision 接 main 的头 0109_member_events（#1560 接 0110_change_ledger 先合）。

Revision ID: 0111_meeting_reflow
Revises: 0109_member_events
Create Date: 2026-12-16
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0111_meeting_reflow"
down_revision: str | None = "0109_member_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("meeting_items") as b:
        b.add_column(sa.Column("tag", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("dest", sa.String(16), nullable=False, server_default=""))
        b.add_column(sa.Column("dest_ref", sa.String(60), nullable=False, server_default=""))
        b.add_column(sa.Column("as_change", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("owner", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("due_on", sa.Date(), nullable=True))
        b.add_column(sa.Column("done_at", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("meetings") as b:
        b.add_column(sa.Column("reflowed_by", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("reflowed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("meetings") as b:
        b.drop_column("reflowed_at")
        b.drop_column("reflowed_by")
    with op.batch_alter_table("meeting_items") as b:
        for c in ("done_at", "due_on", "owner", "as_change", "dest_ref", "dest", "tag"):
            b.drop_column(c)
