---
sample: mp-auto-day10
client: BANK-A
product: SOC
check: auto
slot: -10
entries: 1
days: 10
rule_body: true
why: 入池第 10 天，正文引用具体条款，换版重挂时规则能匹配，自动挂上。
---
# 情形说明（虚拟）

BANK-A 虚拟项目的一条岗位设置做法，Agent 只给了低置信候选进了待挂载池；第 10 天换版重挂时规则命中，自动挂上并出池。
