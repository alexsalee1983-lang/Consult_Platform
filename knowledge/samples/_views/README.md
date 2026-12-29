# 视角投影虚拟样例（六期 #2392）

依据总成 v3.5 6.9 第 3 条与 AC-onto-03：视角之间关系只认 等价 / 子集 / 超集 / 交集，强度 1～10（能力视角可留空 = 等权）；一个条目（交付件槽位）可挂多个视角的多个节点；热力按产品所选视角展开，底数只在中枢算一次，视角是投影。
五类 check：project（SOC 选能力、IRE 选依据，同一控制项挂两个能力项）/ relation / strength / mount / kind，每类至少一正一反；反例含关系“相关”、强度 0 与 11、未登记视角“威胁”（七期冻结项，只作反例）。
规则在 `backend/app/kb/ontology.py`（`parse_capabilities`、`parse_view`、`check_mounts`、`heat_by_view`、`project_capability`）与 `backend/app/products/config.py`（`parse_product` 的 view.view_kind、槽位 `_mounts`）；本目录不改业务代码。
评测题 `knowledge/eval/view_projection.yaml`（VW-*），校验测试 `backend/tests/test_view_projection_eval.py`。
头部字段：sample / client / product / check / spec 造数参数（caps 虚拟能力项、views 产品视图、kinds 所选视角、base 中枢底数、slot_mounts、product_view_kind）/ why。
全部为虚拟素材（BANK-A、GRID-B、MFG-C），能力项名称为虚拟自拟，不收外部能力模型原文。目录以 `_` 开头，`kb-import` 批量导入跳过。
