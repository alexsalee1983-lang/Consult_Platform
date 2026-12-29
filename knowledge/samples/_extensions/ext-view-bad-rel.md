---
sample: ext-view-bad-rel
client: GRID-B
product: IRE
check: view
spec: {"node": {"id": "CAP.EXT.01", "name": "告警分级能力（公司自写）", "ref": "SOC-CMM 编号 S.3.2", "mounts": [{"control": "SOC.ORG.01", "rel": "相关", "strength": 6}]}}
why: 反例：视角映射关系“相关”不在 等价/子集/超集/交集 里，拒收。
---
# 情形说明（虚拟）

GRID-B 虚拟项目知识中心扩展：反例：视角映射关系“相关”不在 等价/子集/超集/交集 里，拒收。
