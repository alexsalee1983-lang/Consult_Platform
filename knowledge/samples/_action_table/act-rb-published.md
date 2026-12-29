---
sample: act-rb-published
client: MFG-C
product: SOC
check: rollback
spec: {"published": true, "reason": "虚拟理由：导错目录回滚"}
why: 已发布批次可回滚；审计只记批次号、理由长度与哈希。
---
# 情形说明（虚拟）

MFG-C 虚拟已发布批次回滚，审计不留理由原文。
