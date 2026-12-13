"""五期 C6① 收尾：停用旧代号 consultant-lead、delivery-pm，调用自动转咨询协调 consult-coordinator。

- 0045 登记咨询协调时注明“旧代号本迁移不停用，经负责人确认后另写迁移停用”；负责人 2026-12-01 确认（“现在做”）。
- 停用后 app/agents/roster.resolve 把对话、交付链、工具、转交里的旧代号转到 consult-coordinator；旧代号仍登记，
  已有对话、运行记录按原代号追溯，授权行不删。
- policy-drafter（C6②）不在本迁移：solution-policy-designer 尚未登记，停用会转到缺“文档生成”授权的 solution-designer。

Revision ID: 0065_retire_c6_first
Revises: 0064_client_docs
Create Date: 2026-12-01
"""
from collections.abc import Sequence

from alembic import op

revision: str = "0065_retire_c6_first"
down_revision: str | None = "0064_client_docs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "('consultant-lead', 'delivery-pm')"


def upgrade() -> None:
    op.execute(f"UPDATE agents SET enabled = false WHERE code IN {OLD}")  # nosec B608  只拼本文件常量（代号、类型清单），无外部输入


def downgrade() -> None:
    op.execute(f"UPDATE agents SET enabled = true WHERE code IN {OLD}")  # nosec B608  只拼本文件常量（代号、类型清单），无外部输入
