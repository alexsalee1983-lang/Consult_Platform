# 投料箱 B2/B3 去向虚拟样例（六期 #2158）

依据总成 v3.5 6.5 入库链路 B2 投料、B3 模板与产品基线新版候选与“步 1～4”。每个样例文件开头 `---` 之间是预期去向头部说明（YAML），正文是投料内容；
评测题在 `knowledge/eval/intake_routes.yaml`（IR-*），一个样例一题，校验测试 `backend/tests/test_intake_routes_eval.py`。

| 去向 route | 步 | 程序口径（app/kb/intake.py 审计 reason） |
|---|---|---|
| guard_reject 机密级退回，原文不保存 | 1 | guard |
| strict_reject 严格保护项目来源拒收，不产生候选 | 2 | strict_tier |
| deid_candidate 去标识后入候选 | 3 | allowed（后台解析时去标识） |
| template_candidate 误投公司模板，移交候选，投料箱只留去向行 | 4 | template |
| client_template_reject 疑似客户模板拒收，引导到交付设置 | 4 | client_template |

六期 #2312（总成 6.4 v3.5“我投的”两种状态、5.11 第 7 条）：题里 `mine` 写投料人在“我投的”看到什么——转模板候选留去向行“已转模板候选 → 公司模板”并链到 公司模板›版本与审批；客户模板拒收与严格保护拒收当场给一句原因、不留行。三类各两例（严格保护覆盖平台项目代号与只填客户代号两条来源）。

全部为虚拟素材（BANK-A、GRID-B、MFG-C），口令、地址均为编造的测试值。目录以 `_` 开头，`kb-import` 批量导入跳过。
