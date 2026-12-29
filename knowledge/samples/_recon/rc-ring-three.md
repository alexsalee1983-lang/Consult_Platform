---
sample: rc-ring-three
client: BANK-A
product: SOC
check: ring
spec: {"domain": "MON", "chapters": [{"ch": "SOC.c1", "slots": [{"id": "s1", "checkpoint": "V.MON.01.1", "layer": "方法", "required": true}]}, {"ch": "SOC.c2", "slots": [{"id": "s2", "checkpoint": "V.MON.02.1", "layer": "实践", "required": false}]}, {"ch": "SOC.c3", "slots": [{"id": "s3", "checkpoint": "V.MON.03.1", "layer": "方法", "required": true}]}], "supply": [{"id": 1, "controls": ["V.MON.01"], "doc_type": "MTD", "grade": "usable", "state": "current"}, {"id": 2, "controls": ["V.MON.02"], "doc_type": "PIT", "grade": "candidate", "state": "current"}]}
why: MON 域三章各一档：领域页状态环与健康总览本域章节计数同取一份对账，可写 1 / 勉强 1 / 不能写 1，本域可写率 33；控制项状态列按同一章节规则。
---
# 情形说明（虚拟）

BANK-A 虚拟项目对账一致性：MON 域三章各一档：领域页状态环与健康总览本域章节计数同取一份对账，可写 1 / 勉强 1 / 不能写 1，本域可写率 33；控制项状态列按同一章节规则。
