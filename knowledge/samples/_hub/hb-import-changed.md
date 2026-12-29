---
sample: hb-import-changed
client: GRID-B
product: SOC
check: import
spec: {"catalog": {"version": "h0", "controls": [{"id": "VHB.ORG.01", "name": "值班职责（虚拟）", "product": "SOC", "domain": "组织与人员", "checkpoints": [{"id": "a", "objective": "已书面明确值班岗位职责（虚拟）", "methods": ["examine", "interview"]}]}, {"id": "VHB.MON.01", "name": "告警分诊（虚拟）", "product": "IRE", "domain": "监测与分析"}]}, "mappings": {"catalog_version": "h0", "frameworks": {"VHBMLPS": {"name": "虚拟依据框架", "version": "2019"}, "VHBISO": {"name": "虚拟方法参考甲（对应 ISO 27001 位置）", "version": "2022", "basis": false}, "VHBCSF": {"name": "虚拟方法参考乙（对应 CSF 位置）", "version": "2.0", "basis": false}, "VHBCMM": {"name": "虚拟能力目录", "version": "v0", "view_kind": "能力", "basis": false}}, "mappings": {"VHB.ORG.01": [{"fw": "VHBMLPS", "clause": "8.1.4", "rel": "交集", "strength": 6}, {"fw": "VHBISO", "clause": "A.5.2", "rel": "交集", "strength": 7}, {"fw": "VHBCMM", "clause": "B1.2", "rel": "子集", "strength": 5}], "VHB.MON.01": [{"fw": "VHBCSF", "clause": "DE.AE-02", "rel": "子集", "strength": 5}]}}, "again": {"catalog": {"version": "h0", "controls": [{"id": "VHB.ORG.01", "name": "值班职责改名（虚拟）", "product": "SOC", "domain": "组织与人员", "checkpoints": [{"id": "a", "objective": "改写后的检查点目标（虚拟）", "methods": ["examine", "interview"]}]}, {"id": "VHB.MON.01", "name": "告警分诊（虚拟）", "product": "IRE", "domain": "监测与分析"}]}, "mappings": {"catalog_version": "h0", "frameworks": {"VHBMLPS": {"name": "虚拟依据框架", "version": "2019"}, "VHBISO": {"name": "虚拟方法参考甲（对应 ISO 27001 位置）", "version": "2022", "basis": false}, "VHBCSF": {"name": "虚拟方法参考乙（对应 CSF 位置）", "version": "2.0", "basis": false}, "VHBCMM": {"name": "虚拟能力目录", "version": "v0", "view_kind": "能力", "basis": false}}, "mappings": {"VHB.ORG.01": [{"fw": "VHBMLPS", "clause": "8.1.4", "rel": "交集", "strength": 6}, {"fw": "VHBISO", "clause": "A.5.2", "rel": "交集", "strength": 7}, {"fw": "VHBCMM", "clause": "B1.2", "rel": "子集", "strength": 5}], "VHB.MON.01": [{"fw": "VHBCSF", "clause": "DE.AE-02", "rel": "子集", "strength": 5}]}}}}
why: 同编号同版本再导入时内容改了名称与检查点目标：不新增也不改已有控制项与检查点，内容修订须走新目录版本。
---
# 情形说明（虚拟）

GRID-B 虚拟中枢与视角素材：同编号同版本再导入时内容改了名称与检查点目标：不新增也不改已有控制项与检查点，内容修订须走新目录版本。
