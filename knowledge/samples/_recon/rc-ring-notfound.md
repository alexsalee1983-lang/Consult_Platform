---
sample: rc-ring-notfound
client: BANK-A
product: SOC
check: ring
spec: {"domain": "MON", "chapters": [{"ch": "SOC.c1", "slots": [{"id": "s1", "checkpoint": "V.MON.01.1", "layer": "方法", "required": true}]}], "supply": [{"id": 1, "controls": ["V.MON.01"], "doc_type": "MTD", "grade": "usable", "state": "current"}], "notfound": ["s1"]}
why: 条目可用但该槽位被标“找不到”：可用降勉强，状态环与健康总览同记勉强 1，原因“找不到”。
---
# 情形说明（虚拟）

BANK-A 虚拟项目对账一致性：条目可用但该槽位被标“找不到”：可用降勉强，状态环与健康总览同记勉强 1，原因“找不到”。
