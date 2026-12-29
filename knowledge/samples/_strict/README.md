# _strict：严格保护五步与保留期规则虚拟样例（六期 #2419）

对应总成 v3.5 5.11 AC-strict-01/02/03/06/10（五步状态，调 `frontend/src/strictSteps.js` 的 `strictSteps`）、AC-strict-05（保留期与不回流，调 `retentionNote`、`NO_BACKFLOW`）。
只用虚拟客户 GRID-B（严格保护）；样例只有去标识摘要卡的元数据与占位符〔部门 N〕〔系统 N〕，不含现场原文与真名。
评测题在 `knowledge/eval/strict_steps.yaml`，由 `frontend/src/strictStepsEval.test.js`（node --test）逐题跑，格式与用词由 `backend/tests/test_strict_gap_rules_eval.py` 校验，不调模型。
