---
sample: act-batch-one
client: BANK-A
product: SOC
check: batch_select
spec: {"ids": 1, "reason": "虚拟理由：口径不清退回"}
why: 已选 1 条可以批量退回；审计只记条数、编号清单哈希、理由哈希。
---
# 情形说明（虚拟）

BANK-A 虚拟批量退回选了 1 条，放行，审计不留理由原文。
