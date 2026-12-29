---
sample: vw-project-two-caps
client: BANK-A
product: SOC
check: project
spec: {"caps": [{"id": "CAP.VS.01", "name": "威胁狩猎（虚拟能力项）", "mounts": [{"control": "SOC.PRC.06", "rel": "交集"}]}, {"id": "CAP.VS.02", "name": "漏洞与失陷联动（虚拟能力项）", "mounts": [{"control": "SOC.PRC.06", "rel": "子集"}, {"control": "SOC.TEC.04", "rel": "交集"}]}], "views": {"SOC": {"controls": [{"id": "SOC.PRC.06"}, {"id": "SOC.TEC.04"}]}, "IRE": {"controls": [{"id": "SOC.PRC.06"}]}}, "kinds": {"SOC": "能力", "IRE": "依据"}, "base": {"SOC.PRC.06": {"checkpoints": {"a": true, "b": true, "c": true}, "fresh": 80, "reliable": 60}, "SOC.TEC.04": {"checkpoints": {}, "fresh": 40, "reliable": 100}}}
why: SOC 选能力视角、IRE 选依据视角，同一控制项 SOC.PRC.06 挂两个能力项：底数对两产品控制项并集只算一次，两个能力项都计入，依据侧落到主域 MON。
---
# 情形说明（虚拟）

BANK-A 虚拟项目视角投影：SOC 选能力视角、IRE 选依据视角，同一控制项 SOC.PRC.06 挂两个能力项：底数对两产品控制项并集只算一次，两个能力项都计入，依据侧落到主域 MON。
