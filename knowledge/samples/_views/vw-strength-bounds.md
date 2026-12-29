---
sample: vw-strength-bounds
client: BANK-A
product: SOC
check: strength
spec: {"caps": [{"id": "CAP.VS.06", "name": "狩猎与漏洞联动（虚拟能力项）", "mounts": [{"control": "SOC.PRC.06", "rel": "交集", "strength": 10}, {"control": "SOC.TEC.04", "rel": "交集", "strength": 1}]}], "views": {"SOC": {"controls": [{"id": "SOC.PRC.06"}, {"id": "SOC.TEC.04"}]}}, "kinds": {"SOC": "能力"}, "base": {"SOC.PRC.06": {"checkpoints": {"a": true, "b": true, "c": true}, "fresh": 80, "reliable": 60}, "SOC.TEC.04": {"checkpoints": {}, "fresh": 40, "reliable": 100}}}
why: 强度取边界 10 与 1 都收；能力项格子按 视图权重 × 强度 加权：够不够 (100×10+0×1)/11=90.91。
---
# 情形说明（虚拟）

BANK-A 虚拟项目视角投影：强度取边界 10 与 1 都收；能力项格子按 视图权重 × 强度 加权：够不够 (100×10+0×1)/11=90.91。
