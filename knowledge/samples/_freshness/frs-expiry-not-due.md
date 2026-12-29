---
sample: frs-expiry-not-due
client: GRID-B
product: SOC
check: expiry
spec: {"doc_type": "MTD", "feedback": 0, "due": false}
why: 反例：未到复审日不处理。
---
# 情形说明（虚拟）

GRID-B 虚拟条目复审日在十天后。
