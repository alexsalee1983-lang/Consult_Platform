---
sample: "db-admin-blocked"
client: "BANK-A"
product: "SOC"
check: "basis"
spec: {"pre": {"defined": true, "product": "dsg", "need_by": "2027-01-10", "chapters": [{"chapter": "dsg.D4.ch3", "status": "blocked"}, {"chapter": "dsg.D4.ch5", "status": "weak"}, {"chapter": "dsg.D5.ch1", "status": "writable"}], "gaps": [{"id": 41, "chapters": ["dsg.D4.ch3"], "pushed": true, "route": "solicit", "state": "open", "need_by": "2027-01-05"}]}, "dcode": "D4", "roles": ["knowledge_admin", "consultant"]}
why: "同上，兼顾问的知识管理员。"
---
虚拟样例（BANK-A），只用于平台规则评测，不含任何真实客户信息。
