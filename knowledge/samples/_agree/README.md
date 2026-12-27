# 批量“同意 Agent 意见”虚拟样例（六期 #2232，后续 #2227）

依据总成 v3.5 6.5 步 7：`POST /api/kb/versions/agree-agent` 对 Agent 已给明确结论的版本成批同意，拿不准、冲突、有使用反馈待复查的跳过。规则在 `backend/app/kb/agree_agent.py`（opinion / _one），本目录只补内容口径，不改代码。
评测题 `knowledge/eval/agree_agent.yaml`（AG-*），校验测试 `backend/tests/test_agree_agent_samples_eval.py`，只调本地函数，不调网络与模型。
头部字段：sample / client / check / spec（findings 取 pass/fail/unsure/conflict，另有状态字段）/ why。
全部为虚拟素材（BANK-A、GRID-B、MFG-C）。目录以 `_` 开头，`kb-import` 批量导入跳过。
