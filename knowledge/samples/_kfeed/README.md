# _kfeed：投料箱规则虚拟样例（六期 #2446）

对应总成 v3.5 6.4 AC-kfeed-01/02/04/11：进展汇总环计数调 `frontend/src/pages/KbIntake.jsx` 的 `intakeSummary`，8 步处理进度调 `stepOf`。
只用虚拟客户 BANK-A、GRID-B、MFG-C；评测题在 `knowledge/eval/kfeed_rules.yaml`，由 `frontend/src/pages/kfeedRulesEval.test.jsx`（vitest）逐题跑，格式与用词由 `backend/tests/test_kfeed_kdeliv_rules_eval.py` 校验，不调模型。
投料去向（AC-kfeed-06/07/08）已由 `knowledge/eval/intake_routes.yaml` 覆盖，“现在最缺”（AC-kfeed-05/09）已由 `knowledge/eval/recon_align.yaml` 覆盖，不重复出题。
