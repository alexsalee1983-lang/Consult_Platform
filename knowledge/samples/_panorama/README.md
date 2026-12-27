# 知识全景条目详情与热力、映射口径虚拟样例（六期 #2220）

依据总成 v3.5 6.1 知识全景与 6.10 动作表：条目详情带出处、层、版本标识（法律写通过日期 + 最新修正日期）、被引用次数；
条目状态列加“已换版”“待认可”，征求意见稿标灰色“参考”；12 域 × 层热力与标准映射环。
规则在 `backend/app/api/kb_items.py`（`_state`、`_detail_marks`）、`backend/app/kb/doc_code.py`（`law_version`）、`backend/app/kb/panorama.py`（`aggregate`），本目录只补内容口径，不改代码。
评测题 `knowledge/eval/panorama_detail.yaml`（PD-*），校验测试 `backend/tests/test_panorama_detail_eval.py`。

头部字段：sample 样例名；client 虚拟客户；product 产品；check 题型（version 版本标识 / state 状态与参考标签 / cited 被引用次数 / heat 热力层归属 / mapping 映射口径）；spec 造数参数；why 说明。
全部为虚拟素材（BANK-A、GRID-B、MFG-C）。目录以 `_` 开头，`kb-import` 批量导入跳过。
