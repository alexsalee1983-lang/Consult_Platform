---
sample: act-audit-hash
client: GRID-B
product: SOC
check: audit_raw
spec: {"detail": {"n": 1, "reason_len": 11, "reason_hash": "<digest>", "ids_sha": "<digest>"}, "raw": "虚拟理由：口径不清退回"}
why: 只记条数、编号清单哈希、理由哈希，判对。
---
# 情形说明（虚拟）

GRID-B 虚拟审计明细只有哈希与条数，判对。
