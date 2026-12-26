# 健康总览虚拟样例（六期 #2228）

依据总成 v3.5 6.2：四态（可写 / 勉强 / 不能写 / 未定义）、原因四类（没有 / 过时 / 不可信 / 找不到）、产品 × 行业 × 地域格、每日快照记规则版本、月度计划补齐卡去重。规则在 `backend/app/kb/reconcile.py`（judge_slot / chapter_status）、`health_snapshot.py`、`month_plan.py`，本目录只补内容口径，不改代码。
评测题 `knowledge/eval/health_overview.yaml`（HO-*），校验测试 `backend/tests/test_health_overview_samples_eval.py`（`test_health_overview_eval.py` 是 Agent 评测题 health-overview.yaml 的覆盖测试，二者不同）。
头部字段：sample / client / product / check / spec 造数参数 / why。
全部为虚拟素材（BANK-A、GRID-B、MFG-C）。目录以 `_` 开头，`kb-import` 批量导入跳过。
