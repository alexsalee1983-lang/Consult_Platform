---
sample: ext-dim-agent-high
client: MFG-C
product: SOC
check: dimension
spec: {"registry": {"effort": {"name": "实施难度", "values": ["低", "中", "高"]}}, "on": "checkpoint", "attrs": {"effort": {"value": "中", "confidence": 0.9}}}
why: 新属性维度：Agent 标注取值置信 0.9（≥0.8），直接用，不转抽检。
---
# 情形说明（虚拟）

MFG-C 虚拟项目知识中心扩展：新属性维度：Agent 标注取值置信 0.9（≥0.8），直接用，不转抽检。
