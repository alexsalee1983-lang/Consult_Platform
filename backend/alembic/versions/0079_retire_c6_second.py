"""五期 C6② 收尾：停用旧代号 solution-designer、policy-drafter，调用自动转方案与制度设计 solution-policy-designer。

- 负责人 2026-12-02 同意停用（“ok”），条件是评测未退步；#643 测试机回归（solpol/soc/dsm/nsg/iso/industry 各 3 轮）未退步。
- 停用后 app/agents/roster.resolve 把对话、交付链、工具、转交里的旧代号转到 solution-policy-designer；旧代号仍登记，
  已有对话、运行记录按原代号追溯，授权行不删。写法同 0065。

Revision ID: 0079_retire_c6_second
Revises: 0069_change_orders
Create Date: 2026-12-03
"""
from collections.abc import Sequence

from alembic import op

revision: str = "0079_retire_c6_second"
down_revision: str | None = "0069_change_orders"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "('solution-designer', 'policy-drafter')"


def upgrade() -> None:
    op.execute(f"UPDATE agents SET enabled = false WHERE code IN {OLD}")  # nosec B608  只拼本文件常量（代号、类型清单），无外部输入


def downgrade() -> None:
    op.execute(f"UPDATE agents SET enabled = true WHERE code IN {OLD}")  # nosec B608  只拼本文件常量（代号、类型清单），无外部输入
