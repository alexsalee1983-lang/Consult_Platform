---
sample: act-batch-empty
client: MFG-C
product: SOC
check: batch_select
spec: {"ids": 0}
why: 缺口与补齐批量条：已选 ≥1 才能确认、退回、转派。
---
# 情形说明（虚拟）

MFG-C 虚拟批量退回一条没选，应被拒。
