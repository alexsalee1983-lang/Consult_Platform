---
sample: hb-view-threat
client: MFG-C
product: SOC
check: view
spec: {"catalog": {"version": "h0", "controls": [{"id": "VHB.ORG.01", "name": "值班职责（虚拟）", "product": "SOC", "domain": "组织与人员", "checkpoints": [{"id": "a", "objective": "已书面明确值班岗位职责（虚拟）", "methods": ["examine", "interview"]}]}, {"id": "VHB.MON.01", "name": "告警分诊（虚拟）", "product": "IRE", "domain": "监测与分析"}]}, "mappings": {"catalog_version": "h0", "frameworks": {"VHBMLPS": {"name": "虚拟依据框架", "version": "2019"}, "VHBISO": {"name": "虚拟方法参考甲（对应 ISO 27001 位置）", "version": "2022", "basis": false}, "VHBCSF": {"name": "虚拟方法参考乙（对应 CSF 位置）", "version": "2.0", "basis": false}, "VHBCMM": {"name": "虚拟能力目录", "version": "v0", "view_kind": "能力", "basis": false}, "VHBATT": {"name": "虚拟威胁框架", "version": "1", "view_kind": "威胁"}}, "mappings": {"VHB.ORG.01": [{"fw": "VHBMLPS", "clause": "8.1.4", "rel": "交集", "strength": 6}, {"fw": "VHBISO", "clause": "A.5.2", "rel": "交集", "strength": 7}, {"fw": "VHBCMM", "clause": "B1.2", "rel": "子集", "strength": 5}], "VHB.MON.01": [{"fw": "VHBCSF", "clause": "DE.AE-02", "rel": "子集", "strength": 5}]}}}
why: 导入 view_kind=威胁 的框架（七期冻结项，只作反例）：依据 / 能力以外的视角拒收，一条不进中枢。
---
# 情形说明（虚拟）

MFG-C 虚拟中枢与视角素材：导入 view_kind=威胁 的框架（七期冻结项，只作反例）：依据 / 能力以外的视角拒收，一条不进中枢。
