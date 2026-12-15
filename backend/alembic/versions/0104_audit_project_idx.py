"""六期 A197 跟进（#1478）：audit_logs 加 (project_code, id) 索引，项目动态时间线按项目倒序翻页不扫全表。

迁移号 0104：#1478 正文要求加索引，开工时查过 main 与未合并 PR 均未占用 0104。
只加索引不改数据；审计表的禁止 UPDATE / DELETE 触发器不受影响。回滚：删索引。

Revision ID: 0104_audit_project_idx
Revises: 0103_edit_rev
Create Date: 2026-12-14
"""
from collections.abc import Sequence

from alembic import op

revision: str = "0104_audit_project_idx"
down_revision: str | None = "0103_edit_rev"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_audit_logs_project_id", "audit_logs", ["project_code", "id"])


def downgrade() -> None:
    op.drop_index("ix_audit_logs_project_id", table_name="audit_logs")
