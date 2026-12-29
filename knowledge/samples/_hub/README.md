# 中枢导入与能力视角目录虚拟样例（六期 #2398）

依据总成 v3.5 6.9 验收用例 AC-onto-01、AC-onto-02：
- AC-onto-01（check: import）：中枢清单与映射同编号同版本再导入一次，不新增、不改已有控制项与检查点；依据框架 `basis=true`，方法参考（ISO 27001、CSF 位置）与能力目录 `basis=false`。
- AC-onto-02（check: capability / view）：能力视角目录覆盖 SOC、IRE 全部控制项，名称公司自写中文、只引 SOC-CMM 编号（不收原文字段）；“依据 / 能力”以外的视角（如七期冻结的威胁视角，只作反例）拒收。
每类 check 至少一正一反。规则在 `backend/app/kb/controls.py`（`import_catalog`、`view_catalog`）与 `backend/app/kb/ontology.py`（`parse_capabilities`、`load`）；覆盖与中文名称两条按 `test_ontology_views.py` 同口径在评测里核；本目录不改业务代码。
评测题 `knowledge/eval/hub_import.yaml`（HB-*），校验测试 `backend/tests/test_hub_import_eval.py`。
头部字段：sample / client / product / check / spec 造数参数（catalog、mappings、again 再导入内容、caps 虚拟能力项、repo 用仓库能力目录、drop_control 去掉挂到该控制项的挂载）/ why。
全部为虚拟素材（BANK-A、GRID-B、MFG-C），控制项编号 VHB.*、框架编号 VHB* 为虚拟，能力项名称为虚拟自拟。目录以 `_` 开头，`kb-import` 批量导入跳过。
