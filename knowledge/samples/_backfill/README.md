# 专家认可后补清单虚拟样例（六期 #2153，供 #1539 引用）

总成 v3.5 6.5“专家认可等人工步骤不挂起，记后补清单”。三类需认可条目各 3 条（公司做法、黄金样例、非公开来源基准数据），
每类“未认可 / 已认可 / 认可后撤回”三种状态各一条；另 2 条干扰项（公开来源 BMK、公开资料 MTD）不需认可、不得进清单。

- `bf-*.md`、`bfx-*.md`：条目文件，`parse_entry` 可解析；客户代号只出现在 `source_detail`（虚拟客户 BANK-A、GRID-B、MFG-C），标题、摘要、正文不写客户代号与原文。
- `states.yaml`：每条的类别、状态、事件序列与期望“是否在清单上”。
- 评测题：`knowledge/eval/backfill_list.yaml`（BF-*），校验测试 `backend/tests/test_backfill_samples_2153.py`。

全部为虚拟素材。目录以 `_` 开头，`kb-import` 批量导入跳过。
