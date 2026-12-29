# _gap：缺口与补齐规则虚拟样例（六期 #2419）

对应总成 v3.5 附录 F.10 示范三 AC-gap-02（状态与原因唯一来源 `reconcile.gap_status`）、AC-gap-04（待认可单列不阻塞，`endorse_pending`）、AC-gap-03（依据层缺口去向，`gap_board._source_of`，与采集白名单同口径）。
只用虚拟客户 BANK-A、GRID-B、MFG-C 与示范网址（example.gov）；评测题在 `knowledge/eval/gap_rules.yaml`，由 `backend/tests/test_strict_gap_rules_eval.py` 逐题跑，不调模型。
