# 本体扩展点规则虚拟样例（六期 #2389）

依据总成 v3.5 6.9 第 6 条扩展点规则表与 AC-onto-07：新视角、新属性维度、新标签、新控制域、新控制项 / 检查点五类接入，每类至少一正一反；另加映射批次校验（关系、强度、资质用语）。
第 7 条七期冻结项（威胁视角、第 13 个统一控制域、管技营维度、热点标签）只作“应拒收 / 不预留”反例（check: frozen），不写正向样例。
规则在 `backend/app/kb/controls.py`（`_validate_controls`、`_validate_mappings`、`import_catalog` 只增不改）、`backend/app/kb/ontology.py`（`check_extensions`、`parse_capabilities`、`_build` 主域与次域）。
评测题 `knowledge/eval/extension_rules.yaml`（EXT-*），校验测试 `backend/tests/test_extension_rules_eval.py`；资质用语反例用 `controls.FORBIDDEN` 的下标取词，文件里不写原词。
头部字段：sample / client / product / check（view / mapping / dimension / tag / domain / control / frozen）/ spec 造数参数 / why。
#2390 已补校验：维度取值置信 ≥0.8 直接用、<0.8 转知识专家抽检（EXT-26～28，`ontology.attr_triage`）；标签有效期到期自动失效、再导入拒收（EXT-29～30），控制项标签不进可写率分子；控制域增删升大版本、批准后重算知识健康快照（`test_kb_expert_signoff.py::test_2390_*`）。删减或降级须该产品的产品专家认可、写理由并进审计（EXT-31～33，`controls.check_reduction` / `reduce`，运维命令 `kb-control-reduce`）；映射批次作者不能自审、须另一名知识专家认可，新视角须业务负责人批（EXT-34～37，`controls.check_batch_approval` / `import_batch`，运维命令 `kb-mapping-import`）。
全部为虚拟素材（BANK-A、GRID-B、MFG-C）。目录以 `_` 开头，`kb-import` 批量导入跳过。
