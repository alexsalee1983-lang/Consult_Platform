# _kprod：产品页规则虚拟样例（六期 #2421）

对应总成 v3.5 6.6 AC-kprod-01/04（问卷页签与题库覆盖率，调 `backend/app/kb/product_page.py` 的 `_slots`）、AC-kprod-04/06（黄金样例来源与用途，调 `_sample`）、AC-kprod-07/10（待审基线候选计数，调 `pending_candidates`）。
只用虚拟客户 BANK-A、GRID-B、MFG-C；评测题在 `knowledge/eval/kprod_rules.yaml`，由 `backend/tests/test_kprod_draft_basis_rules_eval.py` 逐题跑，不调模型。
