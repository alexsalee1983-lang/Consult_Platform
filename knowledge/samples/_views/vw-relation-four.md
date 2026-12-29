---
sample: vw-relation-four
client: GRID-B
product: SOC
check: relation
spec: {"caps": [{"id": "CAP.VS.03", "name": "监测与值守（虚拟能力项）", "mounts": [{"control": "SOC.PRC.01", "rel": "等价"}, {"control": "SOC.PRC.06", "rel": "子集"}, {"control": "SOC.TEC.04", "rel": "超集"}, {"control": "SOC.ORG.03", "rel": "交集"}]}], "views": {"SOC": {"controls": [{"id": "SOC.PRC.01"}, {"id": "SOC.PRC.06"}, {"id": "SOC.TEC.04"}, {"id": "SOC.ORG.03"}]}}, "kinds": {"SOC": "能力"}, "base": {}}
why: 视角之间四种关系 等价/子集/超集/交集 都收，四个挂载都进能力项格子；中枢没有底数时三维按 0 计。
---
# 情形说明（虚拟）

GRID-B 虚拟项目视角投影：视角之间四种关系 等价/子集/超集/交集 都收，四个挂载都进能力项格子；中枢没有底数时三维按 0 计。
