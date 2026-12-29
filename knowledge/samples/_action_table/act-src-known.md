---
sample: act-src-known
client: MFG-C
product: SOC
check: source_confirm
spec: {"key": "https://std.example.org/known/a.html", "whitelisted": true}
why: 白名单内的外部变化直接采集，不出来源确认卡。
---
# 情形说明（虚拟）

MFG-C 虚拟需求指向白名单内网址，直接采集。
