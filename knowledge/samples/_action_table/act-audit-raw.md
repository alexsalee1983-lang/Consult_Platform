---
sample: act-audit-raw
client: BANK-A
product: SOC
check: audit_raw
spec: {"detail": {"n": 1, "reason": "虚拟理由：口径不清退回"}, "raw": "虚拟理由：口径不清退回"}
why: 审计含原文即判错（红线 4）。
---
# 情形说明（虚拟）

BANK-A 虚拟审计明细里写了理由原文，判错。
