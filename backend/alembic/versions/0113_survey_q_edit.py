"""六期 A241（#1598）：问卷页内增删改与增量补发（总成 v3.5 5.13.2 问卷页签）。

survey_prep_items 加 options（闭合选项，空 = 用题库选项）、role（建议填写角色）、skip_if（跳题条件）、
position（部门内排序）、dept（所属部门，按部门分页签）、human（人改）、ver（改动所属问卷版本，0 = 发放前）；
status 新增 drafting / draft（Agent 起草中 / 草稿待确认），channel 新增 evidence（改成访谈“要证据”）。
新表 survey_q_issues：按部门的问卷发放记录（版本、全量 / 增量、题号清单、文件哈希），不存文件正文与答案。
规则只在 app/project/survey_qedit.py。
迁移号 0113（统筹 12-17 改号，0112 归 #1636 现场调研）：#1636 合并前暂接 0111_meeting_reflow 以保 CI 可跑，#1636 合并后合 main 时 down_revision 改为 0112_onsite_research。

Revision ID: 0113_survey_q_edit
Revises: 0111_meeting_reflow
Create Date: 2026-12-17
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0113_survey_q_edit"
down_revision: str | None = "0111_meeting_reflow"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("survey_prep_items") as b:
        b.add_column(sa.Column("options", sa.JSON(), nullable=True))
        b.add_column(sa.Column("role", sa.String(32), nullable=False, server_default=""))
        b.add_column(sa.Column("skip_if", sa.String(200), nullable=False, server_default=""))
        b.add_column(sa.Column("position", sa.Integer(), nullable=False, server_default="0"))
        b.add_column(sa.Column("dept", sa.String(64), nullable=False, server_default=""))
        b.add_column(sa.Column("human", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("ver", sa.Integer(), nullable=False, server_default="0"))
    op.create_table(
        "survey_q_issues",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("dept", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("codes", sa.JSON(), nullable=False),
        sa.Column("file_hash", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "dept", "version", name="uq_survey_q_issues_ver"),
    )


def downgrade() -> None:
    op.drop_table("survey_q_issues")
    with op.batch_alter_table("survey_prep_items") as b:
        for c in ("ver", "human", "dept", "position", "skip_if", "role", "options"):
            b.drop_column(c)
