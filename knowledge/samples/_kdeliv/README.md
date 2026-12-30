# _kdeliv：交付对接规则虚拟样例（六期 #2446）

对应总成 v3.5 6.8 AC-kdeliv-08 写签分离：调 `backend/app/project/quality.py` 的 `writers`（起草人、最后修改人），审阅专家在其中即拦（`expert_refusal` 的 write_sign_separation）。
只用虚拟客户 BANK-A、GRID-B、MFG-C；评测题在 `knowledge/eval/kdeliv_rules.yaml`，由 `backend/tests/test_kfeed_kdeliv_rules_eval.py` 逐题跑，不调模型。
Agent 区隔（AC-kdeliv-06/07）已由 `knowledge/eval/kchain_rules.yaml` 覆盖，同一缺口待认可（AC-kdeliv-09）已由 `knowledge/eval/gap_rules.yaml` 覆盖，不重复出题。
