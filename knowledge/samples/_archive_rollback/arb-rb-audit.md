---
sample: arb-rb-audit
client: GRID-B
product: SOC
check: rollback_audit
spec: {reason_len: 12}
why: 回滚进审计，只记批次号、理由长度与哈希，不记原文。
---
# 情形说明（虚拟）

GRID-B 虚拟批次回滚，审计不留理由原文。
