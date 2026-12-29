---
sample: ext-dim-bad-value
client: GRID-B
product: IRE
check: dimension
spec: {"registry": {"effort": {"name": "实施难度", "values": ["低", "中", "高"]}}, "on": "control", "attrs": {"effort": "极高"}}
why: 反例：维度已登记但取值不在登记取值里，拒收。
---
# 情形说明（虚拟）

GRID-B 虚拟项目知识中心扩展：反例：维度已登记但取值不在登记取值里，拒收。
