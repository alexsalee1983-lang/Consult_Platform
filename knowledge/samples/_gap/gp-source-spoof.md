---
sample: "gp-source-spoof"
client: "GRID-B"
product: "SOC"
check: "source"
spec: {"source_url": "https://law.example.gov.evil.example/fagui/doc/1.html", "gap_key": "示范法规第二号（虚拟）", "sources": [["SR-LAW1", "https://law.example.gov/fagui/"], ["SR-STD2", "https://std.example.gov/biaozhun/"]]}
why: "主机名前缀冒充，不算落在正式来源之下，不给去向。"
---
虚拟样例（GRID-B），只用于平台规则评测，不含任何真实客户信息；严格保护样例只有去标识摘要卡元数据与占位符，不含现场原文。
