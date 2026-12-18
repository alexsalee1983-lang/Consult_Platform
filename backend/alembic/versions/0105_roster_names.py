"""六期 #1483（Agent 规划审视建议 2）：agents.name 对齐名册 roster.NINE。

迁移 0006 登记的“报告与汇报”“知识库建设”在 C6 收敛后应为“报告与客户沟通”“知识建设与萃取”；
handoff._targets() 按名称匹配转交目标，咨询协调 md 分派表同一 PR 改为新名。只改名称，不动代号、授权与启用状态。
回滚：改回旧名。

Revision ID: 0105_roster_names
Revises: 0104_audit_project_idx
Create Date: 2026-12-15
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0105_roster_names"
down_revision: str | None = "0104_audit_project_idx"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RENAMES = (  # 代号, 旧名, 新名
    ("report-writer", "报告与汇报", "报告与客户沟通"),
    ("kb-builder", "知识库建设", "知识建设与萃取"),
)


def _set(pairs: list[tuple[str, str]]) -> None:
    for code, name in pairs:
        op.execute(sa.text("UPDATE agents SET name = :n WHERE code = :c").bindparams(n=name, c=code))


def upgrade() -> None:
    _set([(c, new) for c, _, new in RENAMES])


def downgrade() -> None:
    _set([(c, old) for c, old, _ in RENAMES])
