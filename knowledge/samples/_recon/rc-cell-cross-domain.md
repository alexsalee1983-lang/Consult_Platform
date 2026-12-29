---
sample: rc-cell-cross-domain
client: GRID-B
product: SOC
check: cell
spec: {"domain": "MON", "chapters": [{"ch": "SOC.c1", "slots": [{"id": "s1", "checkpoint": "V.MON.01.1", "layer": "方法", "required": true}, {"id": "s2", "checkpoint": "V.OPS.01.1", "layer": "方法", "required": true}]}], "supply": [{"id": 1, "controls": ["V.MON.01"], "doc_type": "MTD", "grade": "usable", "state": "current"}]}
why: 反例（已知缺陷 #2403）：一章跨 MON、OPS 两域，MON 格热力图按本域槽位为可写，抽屉须同为可写；现抽屉取整章状态为不能写，三处不一致。
---
# 情形说明（虚拟）

GRID-B 虚拟项目对账一致性：反例（已知缺陷 #2403）：一章跨 MON、OPS 两域，MON 格热力图按本域槽位为可写，抽屉须同为可写；现抽屉取整章状态为不能写，三处不一致。
