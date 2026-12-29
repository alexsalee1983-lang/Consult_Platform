---
sample: vw-relation-related
client: GRID-B
product: IRE
check: relation
spec: {"caps": [{"id": "CAP.VS.04", "name": "事件通报（虚拟能力项）", "mounts": [{"control": "SOC.PRC.06", "rel": "相关"}]}, {"id": "CAP.VS.05", "name": "失陷排查（虚拟能力项）", "mounts": [{"control": "SOC.PRC.06", "rel": "交集"}]}]}
why: 反例：能力项只有一条关系“相关”的挂载（不在 等价/子集/超集/交集 里），该挂载拒收，能力项没有可用挂载，整批拒收。
---
# 情形说明（虚拟）

GRID-B 虚拟项目视角投影：反例：能力项只有一条关系“相关”的挂载（不在 等价/子集/超集/交集 里），该挂载拒收，能力项没有可用挂载，整批拒收。
