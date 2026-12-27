---
sample: arb-arc-exclude
client: MFG-C
product: SOC
check: archive_batch
spec: {age_days: 200, count: 3, exclude: 1}
why: 卡内批量确认可逐条排除，只归未排除的。
---
# 情形说明（虚拟）

MFG-C 虚拟三条候选，管理员排除一条后一键归档，审计只记条数与编号清单哈希。
