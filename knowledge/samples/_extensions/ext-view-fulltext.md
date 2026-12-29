---
sample: ext-view-fulltext
client: GRID-B
product: SOC
check: view
spec: {"node": {"id": "CAP.EXT.01", "name": "告警分级能力（公司自写）", "ref": "SOC-CMM 编号 S.3.2", "mounts": [{"control": "SOC.ORG.01", "rel": "交集", "strength": 6}], "text": "（外部能力项原文，许可不清）"}}
why: 反例：许可不清的外部能力项带原文字段，拒收，只收编号。
---
# 情形说明（虚拟）

GRID-B 虚拟项目知识中心扩展：反例：许可不清的外部能力项带原文字段，拒收，只收编号。
