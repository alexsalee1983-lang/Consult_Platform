# _kchain：入库链路与 Agent 区隔规则虚拟样例（六期 #2408）

对应总成 v3.5 6.5 AC-kchain-05（第 4 步黄金样例核签章与终版）、AC-kchain-12（第 8 步抽检暂停规则）、6.8 AC-kdeliv-06/07（Agent 区隔硬规则）。
只用虚拟客户 BANK-A、GRID-B、MFG-C；评测题在 `knowledge/eval/kchain_rules.yaml`，由 `backend/tests/test_kchain_rules_eval.py` 逐题跑，不调模型。

六期 #2411 第二批：`kc-expert-*` 对应 AC-kchain-10/11（专家认可守卫，调 `review.expert_confirmed`、`meta.derive_kind`），`kc-goldrank-*` 对应 AC-kchain-07（满 3 份时只有比最弱一份好才入选，调 `golden_nominate.score`，正文即候选章）。
