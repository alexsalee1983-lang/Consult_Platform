---
sample: vw-mount-multi
client: BANK-A
product: SOC
check: mount
spec: {"slot_mounts": [{"view": "依据", "node": "SOC.PRC.06"}, {"view": "依据", "node": "SOC.PRC.06.a"}, {"view": "能力", "node": "CAP.SVC.05"}, {"view": "能力", "node": "CAP.SVC.06"}]}
why: 一个交付件槽位（条目）挂多个视角的多个节点：依据视角挂控制项与检查点，能力视角挂两个能力项，校验通过。
---
# 情形说明（虚拟）

BANK-A 虚拟项目视角投影：一个交付件槽位（条目）挂多个视角的多个节点：依据视角挂控制项与检查点，能力视角挂两个能力项，校验通过。
