---
sample: rc-cell-stale
client: GRID-B
product: SOC
check: cell
spec: {"domain": "MON", "chapters": [{"ch": "SOC.c1", "slots": [{"id": "s1", "checkpoint": "V.MON.01.1", "layer": "方法", "required": true}]}], "supply": [{"id": 1, "controls": ["V.MON.01"], "doc_type": "MTD", "grade": "usable", "state": "stale"}]}
why: 必填槽位只有过时条目：热力图格、格子抽屉、缺口与补齐三处同为“不能写”，原因同为“过时”。
---
# 情形说明（虚拟）

GRID-B 虚拟项目对账一致性：必填槽位只有过时条目：热力图格、格子抽屉、缺口与补齐三处同为“不能写”，原因同为“过时”。
