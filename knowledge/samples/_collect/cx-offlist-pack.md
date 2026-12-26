---
sample: cx-offlist-pack
client: BANK-A
check: offlist
spec: {whitelist: ["https://pub-a.example.gov.cn/law/"], urls: ["https://pub-a.example.gov.cn/law/a.pdf", "https://other.example.com/law/b.pdf"]}
why: 回传清单里有一个网址不在白名单内：整包拒收，卡落“来源与采集 › 下发包”那一行。
---
# 情形说明（虚拟）

BANK-A 虚拟情形：回传清单里有一个网址不在白名单内：整包拒收，卡落“来源与采集 › 下发包”那一行。
