# 知识中心动作表前置条件与可见角色虚拟样例（六期 #2378）

依据总成 v3.5 6.10 知识中心动作表的“谁能看见”“前置条件（不满足时）”“写什么 / 审计”三列；路由与按钮已由 #1907、#2341、#1875 补齐，本目录只补内容口径，不改代码。
规则在 `backend/app/kb/review.py`（不认可自己的）、`backend/app/project/doc_templates.py`（版式认可：作者不能自审、前一环已过）、`backend/app/kb/acquisition.py`、`backend/app/kb/gap_pool.py`（来源确认）、`backend/app/kb/cite_archive.py`（归档候选）、`backend/app/project/capacity_trade.py`（16 小时取舍卡）、`backend/app/kb/gap_ops.py`（批量条）、`backend/app/kb/batches.py`（批次回滚）。
评测题 `knowledge/eval/action_table.yaml`（ACT-*），校验测试 `backend/tests/test_action_table_eval.py`。
头部字段：sample / client / product / check（self_approve / self_review / source_confirm / source_held / archive / capacity / batch_select / rollback / prev_step / visibility / audit_raw）/ spec 造数参数 / why。
全部为虚拟素材（BANK-A、GRID-B、MFG-C）。目录以 `_` 开头，`kb-import` 批量导入跳过。
