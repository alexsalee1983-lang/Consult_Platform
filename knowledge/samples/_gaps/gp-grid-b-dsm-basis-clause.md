---
sample: gp-grid-b-dsm-basis-clause
client: GRID-B
product: DSM
layer: 依据
doc_type: SRC
red: true
reasons: [stale]
signals: {external: 2, schedule: 1}
how: 对账：过时 · 外部变化 2 次 · 定时巡检 1 次
tags: [依据层, 外部变化]
fill_to: basis
mount: DSM:数据分类分级
why: 数据分类分级依据的国家标准出了新版，库里是旧版，对账判过时；公开资料，去来源与采集看该标准所在下发包那一行的采集结果。
---
# 缺口说明（虚拟）

GRID-B 虚拟项目的数据安全差距分析章节引用的分类分级标准条款已过时，章节不能写。
新版原件由采集机按下发包下载回传，平台核对批次哈希后走知识审核入库；不需要专家口述。
