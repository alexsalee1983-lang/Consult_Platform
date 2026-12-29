---
sample: ext-tag-expired
client: GRID-B
product: SOC
check: tag
spec: {"registry": {"季度专项": {"name": "季度专项", "expires": "2026-06-30"}}, "tags": ["季度专项"], "today": "2026-12-01"}
why: 反例：标签有效期已过，自动失效，再导入带它的控制项拒收。
---
# 情形说明（虚拟）

GRID-B 虚拟项目知识中心扩展：反例：标签有效期已过，自动失效，再导入带它的控制项拒收。
