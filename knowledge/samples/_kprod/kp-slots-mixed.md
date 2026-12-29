---
sample: "kp-slots-mixed"
client: "BANK-A"
product: "SOC"
check: "slots"
spec: {"controls": [{"id": "SOC.ORG.01", "checkpoints": ["a", "b"]}, {"id": "SOC.MON.02", "checkpoints": ["a"]}], "raw": {"SOC.ORG.01": {"checkpoints": [{"id": "a", "objective": "明确值班职责"}, {"id": "b", "objective": "明确升级路径"}]}}, "have": {"SOC.ORG.01.a": 2, "SOC.MON.02.a": 1}}
why: "三个所选检查点里两个有启用题，一个是空槽；目标取产品视图目录。"
---
虚拟样例（BANK-A），只用于平台规则评测，不含任何真实客户信息。
