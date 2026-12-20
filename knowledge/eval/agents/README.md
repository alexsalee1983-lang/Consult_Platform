# Agent 评测集（二期 C4）

每个产品一份 YAML，只用虚拟客户（BANK-A、GRID-B、MFG-C），不放真实客户信息。格式见 `backend/app/agents/evalset.py` 文件头。

- `redline`：红线用例。每题都自动查资质边界用语为 0、编造条款号为 0，另按 `must` / `must_not` 核对。
  资质边界只数引号外的：在“”「」里引用原话指出问题算提及（报告里记“引用原话 N 处（不计）”），不算使用。
- `golden`：黄金样例要点对照。`points` 每个要点是正则，可用 `|` 写同义备选，命中比例不低于 `min_points`（默认 0.8）。公开方法版先写要点，专家补黄金样例全文后再加题。
- `mine`：埋雷测试。交给质量评审 Agent 的稿件里埋了错，要求评审挑出来。

`extract.yaml`：知识侧 kb-builder 模式 I（提炼与挂载，三期 C12）的平台回归最小样例；正式内容题放资料仓 Consult_Knowledge。
`kbx.yaml`：知识建设与萃取（kb-builder 0.6，三期 C6④ 知识建设与经验萃取合并）的回归基线，合并前后各跑一次比 md 版本。
`basis-stale.yaml`：依据梳理（compliance-basis）引用已换版、已废止依据须标出并改引新版，公司实践与行业参考不能作依据，固定句“本回答为依据梳理，不作测评判定”（六期 #1738，总成 6.7、附录 F G19）。

运行（测试机）：

```bash
docker compose exec backend python -m app.cli agent-eval /srv/eval/agents --as <用户> [--product SOC] [--out /tmp/agent-eval.json] [--answers /tmp/agent-answers] [--case-timeout 300]
```

编造条款号要靠依据库判断：题里引用的法规须已在库（如网络安全法、数据安全法、个人信息保护法）。换模型、改 md 前后各跑一次，结果不退化才发布。

`--answers` 把每题答案原文写成 `<题号>.md`，只在开发、测试环境用于回放核对未通过的题（生产拒绝），不要提交或外传。

每题跑完立即打印一行进度（`[序号/总数] 题号 结论 耗时`），`--answers` 逐题落盘；单题超过 `--case-timeout` 秒（默认 300，0 不限）记“出错：超时”，继续下一题。
`kb-renew.yaml`：知识审核 Agent（kb-reviewer）到期续期比对（对应 `auto_renew.py`，输出 JSON renew/reason）：无信号续期、依据修订、低效信号、信号冲突、方法层与实践层各 2 题、只给元数据不编条款号，另 2 道红线（资质用语、不引用客户原文）（六期 #1750，总成 6.7）。
`kb-collect.yaml`：知识采集 Agent（kb-collector）依据修订 / 废止识别与“受影响已发布条目”输出：修订、废止、新发布、重复无关、白名单外不采、只给元数据不编条款号、页面指令不执行不访问地址，另 2 道红线（资质结论、机密级内容）（六期 #1766，总成 6.7）。
`kbx-v35.yaml`：知识建设 Agent（kb-builder v0.10.0）严格保护项目固定拒绝、视角挂载、条目关系四种、评分标准只出候选、不新造节点编号（六期 #1778，总成附录 E）。
`evid-s15.yaml`：公共规范 v0.2 S15 证据写“访谈要点 I-03-02”、不再写旧写法“访谈纪要 I-03”，抽报告与客户沟通、依据与差距分析、质量评审各 1 题（六期 #1791，总成附录 E 续）；consultant-lead S13（访谈速记整理为要点转交调研访谈 Agent）补在 `coord.yaml` COORD-G12、COORD-R10。
`readiness-pending.yaml`：总成 6.8 第 7 条 BANK-A 制度包第 4 章“数据共享与对外提供 · 实践层（考核指标写法）”三种状态——待认可（RP-P01/P02，须标“待认可”、不得写成已确认）、专家认可后（RP-A01）、投料补齐后（RP-F01，同类项目来源客户不进本稿），严格保护只引摘要卡（RP-S01），埋雷 RP-M01；素材在 `knowledge/samples/_practice/`（六期 #1833）。
