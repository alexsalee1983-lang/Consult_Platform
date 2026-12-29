---
sample: ext-dim-agent-bad-conf
client: MFG-C
product: SOC
check: dimension
spec: {"registry": {"effort": {"name": "实施难度", "values": ["低", "中", "高"]}}, "attrs": {"effort": {"value": "低", "confidence": 1.5}}}
why: 反例：Agent 标注置信 1.5 越界（只认 0～1），拒收。
---
# 情形说明（虚拟）

MFG-C 虚拟项目知识中心扩展：反例：Agent 标注置信 1.5 越界（只认 0～1），拒收。
