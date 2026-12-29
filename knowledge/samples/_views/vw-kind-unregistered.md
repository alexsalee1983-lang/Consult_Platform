---
sample: vw-kind-unregistered
client: GRID-B
product: SOC
check: kind
spec: {"product_view_kind": "威胁", "views": {"SOC": {"controls": [{"id": "SOC.PRC.06"}]}}, "kinds": {"SOC": "威胁"}, "base": {"SOC.PRC.06": {"checkpoints": {"a": true, "b": true, "c": true}, "fresh": 80, "reliable": 60}, "SOC.TEC.04": {"checkpoints": {}, "fresh": 40, "reliable": 100}}}
why: 反例：产品选未登记视角“威胁”（七期冻结项），产品配置拒收；热力不按未登记视角展开，回落依据视角。
---
# 情形说明（虚拟）

GRID-B 虚拟项目视角投影：反例：产品选未登记视角“威胁”（七期冻结项），产品配置拒收；热力不按未登记视角展开，回落依据视角。
