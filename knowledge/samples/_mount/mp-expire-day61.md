---
sample: mp-expire-day61
client: GRID-B
product: SOC
check: expire
slot: -11
entries: 1
days: 61
rule_body: true
why: 入池满 60 天仍没挂上，降为普通参考，不再自动挂。
---
# 情形说明（虚拟）

GRID-B 虚拟条目入池第 61 天，已过 60 天时限；条目照常发布、检索可见，但不计入池、不出卡、不再自动挂，降级只记一次审计。
