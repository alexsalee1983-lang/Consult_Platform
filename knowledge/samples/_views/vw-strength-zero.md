---
sample: vw-strength-zero
client: MFG-C
product: SOC
check: strength
spec: {"caps": [{"id": "CAP.VS.07", "name": "日志留存（虚拟能力项）", "mounts": [{"control": "SOC.TEC.04", "rel": "交集", "strength": 0}]}]}
why: 反例：视角映射强度 0 越界（只认 1～10 或留空），拒收。
---
# 情形说明（虚拟）

MFG-C 虚拟项目视角投影：反例：视角映射强度 0 越界（只认 1～10 或留空），拒收。
