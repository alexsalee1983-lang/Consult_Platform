---
sample: vw-project-unknown-control
client: MFG-C
product: SOC
check: project
spec: {"caps": [{"id": "CAP.VS.01", "name": "威胁狩猎（虚拟能力项）", "mounts": [{"control": "SOC.PRC.06", "rel": "交集"}]}, {"id": "CAP.VS.02", "name": "漏洞与失陷联动（虚拟能力项）", "mounts": [{"control": "SOC.PRC.06", "rel": "子集"}, {"control": "SOC.TEC.04", "rel": "交集"}]}], "views": {"SOC": {"controls": [{"id": "SOC.PRC.06"}, {"id": "SOC.ZZZ.99"}]}}, "kinds": {"SOC": "能力"}, "base": {"SOC.PRC.06": {"checkpoints": {"a": true, "b": true, "c": true}, "fresh": 80, "reliable": 60}, "SOC.TEC.04": {"checkpoints": {}, "fresh": 40, "reliable": 100}}}
why: 反例：能力视角产品视图选了中枢没有的控制项，拒收，不出热力格子（视角只是投影，不另起底数）。
---
# 情形说明（虚拟）

MFG-C 虚拟项目视角投影：反例：能力视角产品视图选了中枢没有的控制项，拒收，不出热力格子（视角只是投影，不另起底数）。
