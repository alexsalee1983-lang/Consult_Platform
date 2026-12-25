---
key: soc-alert-grading-practice-note
title: 告警四级分级与响应时限的业界通行对照
layer: L5
domain: OPS
product: SOC
doc_type: PIT
stage: 设计
capabilities: [运营]
industries: [通用]
source_type: public
source_detail: 示范条目（开发侧按业界通行做法整理，用于演示“佐证”关系，正式入库前需专家改写或替换）
summary: 业界多数 SOC 采用四级告警分级，一级 15 分钟内响应；分级过细会导致一线判级不一致。
relations:
  - {relation: 佐证, to: soc-alert-grading}
---

## 观察

公开的 SOC 建设资料和多数托管服务约定都采用四级告警分级：一级（紧急）15 分钟内响应，二级 1 小时内，三级当班处理，四级汇总周报。

## 踩坑

分级超过五级时，一线分析员判级一致性明显下降，同一告警在不同班次被判成不同级别；建议保持四级，用“影响范围 × 资产重要性”两个维度判级。

本条佐证“告警分级”方法条目的四级划分与响应时限。
