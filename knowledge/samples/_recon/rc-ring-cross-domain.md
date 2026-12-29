---
sample: rc-ring-cross-domain
client: GRID-B
product: SOC
check: ring
spec: {"domain": "MON", "chapters": [{"ch": "SOC.c1", "slots": [{"id": "s1", "checkpoint": "V.MON.01.1", "layer": "方法", "required": true}, {"id": "s2", "checkpoint": "V.OPS.01.1", "layer": "方法", "required": true}]}], "supply": [{"id": 1, "controls": ["V.MON.01"], "doc_type": "MTD", "grade": "usable", "state": "current"}]}
why: 反例（陷阱）：整章因 OPS 域必填槽位缺而不能写，但 MON 域章节计数只看落在本域的槽位，记可写 1；不能拿整章状态去数本域。
---
# 情形说明（虚拟）

GRID-B 虚拟项目对账一致性：反例（陷阱）：整章因 OPS 域必填槽位缺而不能写，但 MON 域章节计数只看落在本域的槽位，记可写 1；不能拿整章状态去数本域。
