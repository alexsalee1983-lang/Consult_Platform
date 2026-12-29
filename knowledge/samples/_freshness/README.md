# 保鲜与变化监测虚拟样例（六期 #2381）

依据总成 v3.5 6.7 保鲜与变化监测五行（触发 / 状态 / 谁处理 / 项目侧 / 指标）；规则已由 B59、B81、#1586、#1671、#1695、A134、#1188 落地，本目录只补内容口径，不改代码。
规则在 `backend/app/kb/basis_downgrade.py`（依据修订 / 废止降级）、`backend/app/kb/auto_renew.py`（到期自动续期与分流、指标）、`backend/app/kb/controls.py`（视角映射换版、条目关系“取代”）、`backend/app/project/kb_impact.py`（在途“依据已换版”）、`backend/app/project/loops.py`（已签勘误卡）、`backend/app/services/quality_incidents.py`（引用已废止依据）。
评测题 `knowledge/eval/freshness.yaml`（FRS-*），校验测试 `backend/tests/test_freshness_eval.py`。
头部字段：sample / client / product / check（basis_change / expiry / framework / relation / section_choice / signed / quality / metric）/ spec 造数参数 / why。
全部为虚拟素材（BANK-A、GRID-B、MFG-C）。目录以 `_` 开头，`kb-import` 批量导入跳过。
