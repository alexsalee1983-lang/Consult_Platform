---
sample: rc-cell-optional-missing
client: BANK-A
product: SOC
check: cell
spec: {"domain": "MON", "chapters": [{"ch": "SOC.c1", "slots": [{"id": "s1", "checkpoint": "V.MON.01.1", "layer": "方法", "required": true}, {"id": "s2", "checkpoint": "V.MON.02.1", "layer": "样例", "required": false}]}], "supply": [{"id": 1, "controls": ["V.MON.01"], "doc_type": "MTD", "grade": "usable", "state": "current"}]}
why: 可选样例层缺：章节勉强（非必填、非依据层的缺不阻塞），三处同为“勉强”、原因“没有”。
---
# 情形说明（虚拟）

BANK-A 虚拟项目对账一致性：可选样例层缺：章节勉强（非必填、非依据层的缺不阻塞），三处同为“勉强”、原因“没有”。
