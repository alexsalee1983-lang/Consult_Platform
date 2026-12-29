---
sample: vw-kind-capability
client: BANK-A
product: SOC
check: kind
spec: {"product_view_kind": "能力", "views": {"SOC": {"controls": [{"id": "SOC.PRC.06"}]}}, "kinds": {"SOC": "能力"}, "base": {"SOC.PRC.06": {"checkpoints": {"a": true, "b": true, "c": true}, "fresh": 80, "reliable": 60}, "SOC.TEC.04": {"checkpoints": {}, "fresh": 40, "reliable": 100}}}
why: SOC 产品配置 view.view_kind 选能力，热力按仓库能力视角目录展开到 CAP.SVC.05。
---
# 情形说明（虚拟）

BANK-A 虚拟项目视角投影：SOC 产品配置 view.view_kind 选能力，热力按仓库能力视角目录展开到 CAP.SVC.05。
