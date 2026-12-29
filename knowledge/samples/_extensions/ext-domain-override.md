---
sample: ext-domain-override
client: BANK-A
product: SOC
check: domain
spec: {"product": "SOC", "overrides": {"EXT.MON.01": "IAM"}, "secondary": {"EXT.MON.01": ["IAM", "MON"]}}
why: 控制项改挂主域：每个控制项只挂一个主域，次域里写了主域也被剔除。
---
# 情形说明（虚拟）

BANK-A 虚拟项目知识中心扩展：控制项改挂主域：每个控制项只挂一个主域，次域里写了主域也被剔除。
