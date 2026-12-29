---
sample: rc-ring-grey
client: MFG-C
product: SOC
check: ring
spec: {"domain": "MON", "chapters": [{"ch": "SOC.c1", "slots": [{"id": "s1", "checkpoint": "V.OPS.01.1", "layer": "方法", "required": true}]}], "supply": []}
why: 反例：本产品没有落在 MON 域的槽位，格子灰（需求未定义），只给 undefined，可写率空，不出 0/0 也不出可写 0。
---
# 情形说明（虚拟）

MFG-C 虚拟项目对账一致性：反例：本产品没有落在 MON 域的槽位，格子灰（需求未定义），只给 undefined，可写率空，不出 0/0 也不出可写 0。
