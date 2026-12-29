---
sample: ext-dim-raw-field
client: MFG-C
product: SOC
check: dimension
spec: {"registry": {}, "on": "control", "field": {"owner_dept": "运维部"}}
why: 反例：绕开 attrs 直接在控制项上加新字段，拒收，新维度须走 attrs 并先登记。
---
# 情形说明（虚拟）

MFG-C 虚拟项目知识中心扩展：反例：绕开 attrs 直接在控制项上加新字段，拒收，新维度须走 attrs 并先登记。
