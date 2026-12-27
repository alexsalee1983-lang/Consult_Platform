---
key: ot-alert-night-practice
title: 生产网告警夜间处置的公司做法（待认可）
layer: L5
domain: OPS
product: SOC
doc_type: CAS
stage: 设计
capabilities: [运营]
industries: [制造]
tags: [实践层, 待认可]
source_type: expert
source_detail: 虚拟样例：按 MFG-C 虚拟项目情形整理的公司做法草稿（AI 基线，已去标识），已发布标待认可，等知识专家认可（D2，进后补清单，不阻塞）
summary: 生产网告警夜间不远程阻断，托管方只做初筛和电话升级，处置由客户值班工程师现场确认后执行。
applicability: 制造业生产网（工控）告警的夜间处置；其他行业须专家确认后再用。
---

## 背景

制造业客户的生产网停机代价高，夜间远程阻断可能误停产线。

## 做法

- 生产网告警夜间由托管方初筛，不做远程阻断或隔离；
- 判为一级的，电话升级客户值班工程师，由其到现场确认后再处置；
- 办公网告警仍按通用夜间值守做法处理。

## 状态

本条为公司做法，尚待知识专家认可；引用时须标明“待认可”。
