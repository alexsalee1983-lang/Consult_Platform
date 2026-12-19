# 能力视角目录 v0 自查清单（#1699，2026-12-19）

对象：`knowledge/controls/capability_v0.yaml`（#1584 O6，`ref_checked: false`）。依据：总成 v3.5 6.9 第 2 条、D5；术语表 T30、T31。
范围：只做内容自查和评测补题，不改平台代码、不改 `agents/*.md`。SOC-CMM 原文不收；下面的 `ref` 判断请知识专家对照许可范围内的原表核对，本清单不引原文。

## 一、总体结论

| 检查项 | 结论 |
|---|---|
| 名称、归并口径公司自写，无 SOC-CMM 原文照抄 | 通过：16 项名称都是中文自拟归并名，无原文字段（`test_capability_names_company_written_refs_only` 已校验无 `text` 字段） |
| `ref` 格式统一“域 序号” | 通过：15 项为 `Business/People/Process/Technology/Services` + 空格 + 序号；公司自设 1 项（CAP.IRE.01）留空 |
| 每项至少挂一个中枢控制项 | 通过：最少 1 个（CAP.BUS.01、CAP.TEC.02、CAP.SVC.04），SOC 37 项、IRE 35 项控制项全覆盖（`test_capability_covers_every_soc_ire_control`） |
| 关系只用 等价 / 子集 / 超集 / 交集 | 通过：现全为“交集”（保守默认）；细化建议见第三节，待专家定 |
| `strength` 待补 | 通过：全部留空（D5，许可法务答复前不填） |
| 用语扫描（资质边界、术语表） | 通过：无“测评结论、密评结论、认证结论、通过测评、满足等保”等；文件头原“成熟度初判”不在三个允许说法里，已改为“差距分析、整改建议的组织方式（成熟度按评分标准 1～5 级）” |
| 需改 `agents/*.md` | 无 |

## 二、能力项 × 问题（请知识专家核对 ref）

| 位置（能力项） | 现 ref | 问题 | 建议 |
|---|---|---|---|
| CAP.BUS.01 运营定位与运营制度 | Business 3 | 只挂 SOC.ORG.05 一项；“运营制度”也可能落在 Business 的策略类编号 | 核 ref 取 3 还是策略类编号；单一 ref 字段放不下两个时取主项 |
| CAP.BUS.02 治理、指标与管理汇报 | Business 4 | “管理汇报”与 Process 域的报告与沟通类编号重叠 | 核是否应拆出“汇报”挂 Process 域，或维持 Business 4 并在口径里写明 |
| CAP.PPL.01 人员编制、值守与协同 | People 2 | 编制（人数）与角色层级在 SOC-CMM 里可能分属不同编号 | 核取 People 1 还是 People 2 |
| CAP.PPL.02 培训、演练与知识沉淀 | People 5 | 含 SOC.PRC.08 处置手册与知识沉淀，SOC-CMM 的知识管理可能单列编号 | 核是否拆出“知识沉淀”另立能力项（ref 取知识管理编号） |
| CAP.PRC.01 运营管理与持续改进 | Process 1 | 挂了 IRE.GOV.01、IRE.GOV.04（事件复盘整改），口径偏宽 | 核 ref；口径可写明“含事件后整改跟踪” |
| CAP.PRC.02 用例管理与检测有效性 | Process 4 | 含 SOC.MET.04 检测有效性验证；新版 SOC-CMM 可能把检测工程与验证单列 | 核所用 SOC-CMM 版本；若单列，SOC.MET.04 宜另挂 |
| CAP.TEC.01 监测平台与数据源覆盖 | Technology 1 | 挂 9 项，偏大；含 SOC.TEC.09 平台可用性与容灾（更像设施与运行保障） | 核 Technology 域编号在所用版本中的顺序；SOC.TEC.09 是否改挂运行保障类 |
| CAP.TEC.02 自动化与编排 | Technology 4 | SOC.TEC.03“平台与自动化”只挂这里，其“平台”部分未进 CAP.TEC.01 | 核 Technology 域里自动化编排的序号；考虑 SOC.TEC.03 同时挂 CAP.TEC.01（交集） |
| CAP.SVC.01 安全监测与告警研判 | Services 1 | 无明显问题 | 核 ref |
| CAP.SVC.02 事件管理与通报 | Services 2 | 挂 16 项，热力格子过粗；通报类（IRE.RPT.*、BNK.03、PWR.03/04）与处置类混在一起 | 核 ref；考虑拆出公司自设“事件通报与报告”（ref 留空） |
| CAP.SVC.03 事件分析、取证与影响评估 | Services 3 | 含 IRE.PWR.02 工控系统取证与恢复，“恢复”部分与 CAP.IRE.01 重叠 | 核 ref；关系维持交集即可 |
| CAP.SVC.04 威胁情报运用 | Services 4 | 只挂 SOC.PRC.03，名称同义 | 核 ref；关系可细化为“等价” |
| CAP.SVC.05 威胁狩猎与失陷排查 | Services 5 | 含 IRE.DET.03 失陷指标排查 | 核 ref；两项关系可细化为“超集” |
| CAP.SVC.06 漏洞与暴露管理联动 | Services 6 | 无明显问题 | 核 ref |
| CAP.SVC.07 日志管理与留存 | Services 7 | 无明显问题 | 核 ref；IRE.DET.02 含“监测覆盖”，维持交集 |
| CAP.IRE.01 防护加固与恢复 | （空） | 公司自设项；编号段用 IRE，与其他按 SOC-CMM 域分段（BUS/PPL/PRC/TEC/SVC）不一致 | 编号只增不改，维持；口径写明“SOC-CMM 无对应” |

## 三、关系细化建议（不在本 PR 改值，待专家定）

- 现全为“交集”，聚合不受影响（只用 strength，且待补等权）。
- 名称同义、单挂的：CAP.SVC.04 ↔ SOC.PRC.03 宜“等价”。
- 控制项整体落在能力项内的：CAP.SVC.05 ↔ SOC.PRC.06、IRE.DET.03；CAP.SVC.02 ↔ IRE.RPT.01～03；CAP.IRE.01 ↔ IRE.REC.01～03 宜“超集”（关系为“能力项相对控制项”）。
- 能力项只覆盖控制项一部分的：CAP.TEC.02 ↔ SOC.TEC.03 宜“子集”。

## 四、评测题

`knowledge/eval/capability_view.yaml` 8 题（SOC 4、IRE 4；虚拟客户 BANK-A、GRID-B、MFG-C）：能力项展开到的控制项、控制项落到的能力项、视图选中控制项后的能力视角热力格子。
由 `backend/tests/test_capability_eval.py` 逐题跑；采纳第二、三节的挂载调整时须同步改题。
