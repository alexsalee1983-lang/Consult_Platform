# 对账一致性虚拟样例（六期 #2402）

依据总成 v3.5 6.9 的 AC-kpano-12（领域页控制项状态环与健康总览本域章节数取同一对账）、AC-health-11（同一格在热力图、格子抽屉、缺口与补齐三处状态四态、原因四类一致）、AC-kfeed-09（投料箱“现在最缺”后端最多 3 条，按统一紧迫度）。
三类 check：ring / cell / wanted；ring 与 cell 用虚拟槽位（检查点 `V.<域>.<nn>.<n>`）与虚拟条目跑 `reconcile()`，wanted 往缺口池写虚拟缺口后调 `intake.wanted()`。
规则在 `backend/app/kb/reconcile.py`（`reconcile`、`chapter_status`、`states_by_control`、`_chapter_counts`、`_domain_rate`、`_page_cell`、`collect_gaps`、`gap_status`）与 `backend/app/kb/intake.py`（`wanted`）；本目录不改业务代码。
RC-08（跨域章节抽屉状态）是已登记缺陷 #2403，按 AC 写期望，测试里 xfail(strict)，修好后去掉 known_gap 即转正。
评测题 `knowledge/eval/recon_align.yaml`（RC-*），校验测试 `backend/tests/test_recon_align_eval.py`。
头部字段：sample / client / product / check / spec 造数参数（domain 看哪一域、chapters 章节与槽位、supply 虚拟条目、notfound 标找不到的槽位、gaps 虚拟缺口）/ why。
全部为虚拟素材（BANK-A、GRID-B、MFG-C）。目录以 `_` 开头，`kb-import` 批量导入跳过。
