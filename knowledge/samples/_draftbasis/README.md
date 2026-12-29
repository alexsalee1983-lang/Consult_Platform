# _draftbasis：起草依据齐规则虚拟样例（六期 #2421）

对应总成 v3.5 附录 F.10 AC-draft-basis-01～03：依据取 kb-precheck 本交付件章节（唯一数据源 2.12），调 `frontend/src/components/draftBasis.js` 的 `draftBasis`、`basisTip` 与 `frontend/src/gate0.js` 的 `fillLink`。
只用虚拟客户 BANK-A、GRID-B、MFG-C；评测题在 `knowledge/eval/draft_basis.yaml`，由 `frontend/src/components/draftBasisEval.test.jsx`（vitest）逐题跑，格式与用词由 `backend/tests/test_kprod_draft_basis_rules_eval.py` 校验，不调模型。
模型不可用时按 F.3 置灰属按钮组件（`ModelDown.jsx`），已由 `draftBasis1898.test.jsx` 覆盖，不出题。
