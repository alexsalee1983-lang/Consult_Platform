# 手工回滚与归档候选虚拟样例（六期 #2223）

依据总成 v3.5 6.5“手工回滚（走查 B6）”“归档（走查 B9）”与 6.10 动作表。规则在 `backend/app/kb/cite_archive.py`（candidates / confirm）、`backend/app/kb/batches.py`（rollback / undo_rollback）、`backend/app/kb/ingest_run.py`（resolve、RESOLVE_DECISIONS），本目录只补内容口径，不改代码。
评测题 `knowledge/eval/archive_rollback.yaml`（AR-*），校验测试 `backend/tests/test_archive_rollback_eval.py`。
头部字段：sample / client / product / check（archive 候选 / archive_batch 批量排除 / rollback 理由必填 / rollback_audit 审计 / rollback_flow 免审批可撤回 / exception_actions 例外按钮）/ spec 造数参数 / why。
全部为虚拟素材（BANK-A、GRID-B、MFG-C）。目录以 `_` 开头，`kb-import` 批量导入跳过。
