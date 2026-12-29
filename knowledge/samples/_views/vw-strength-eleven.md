---
sample: vw-strength-eleven
client: GRID-B
product: SOC
check: strength
spec: {"caps": [{"id": "CAP.VS.01", "name": "威胁狩猎（虚拟能力项）", "mounts": [{"control": "SOC.PRC.06", "rel": "交集"}]}, {"id": "CAP.VS.08", "name": "资产联动（虚拟能力项）", "mounts": [{"control": "SOC.TEC.04", "rel": "交集", "strength": 11}]}]}
why: 反例：同批另一能力项合规，但 CAP.VS.08 强度 11 越界，拒收并点名该挂载。
---
# 情形说明（虚拟）

GRID-B 虚拟项目视角投影：反例：同批另一能力项合规，但 CAP.VS.08 强度 11 越界，拒收并点名该挂载。
