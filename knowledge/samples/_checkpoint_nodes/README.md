# 检查点评分标准与证据项节点示范（六期 #2201，总成 6.0 第 2 条、F.10 AC-onto-06）

全部为虚拟示范（BANK-A 的 SOC 产品 3 个检查点，GRID-B 1 个对照检查点），判据公司自写，不抄标准原文，不含结论性用语。
目录以 `_` 开头，`kb-import` 批量导入跳过；节点不是条目，没有导入命令，由回归测试
`backend/tests/test_kb_checkpoint_node_samples_2201.py` 读入并校验，平台回归题在 `knowledge/eval/checkpoint_nodes.yaml`（N001～N008，程序判定，不调模型）。

| 文件 | 内容 |
|---|---|
| `catalog.yaml` | 4 个示范控制项各 1 个检查点（编号前缀 DEMO，不进正式中枢） |
| `nodes.yaml` | 评分标准与证据项节点 |

节点字段（对应表 `kb_checkpoint_nodes`）：

| 字段 | 评分标准 rubric | 证据项 evidence |
|---|---|---|
| `checkpoint` | 控制项编号.检查点号 | 同左 |
| `code` / `version` | 节点编号 / 版本，同编号出新版则新增一行，各版并存 | 同左 |
| `levels` | 1～5 级判据，每级一句，必须齐全 | — |
| `accepted_sources` | — | 可接受来源（至少一项） |
| `validity_months` | — | 有效期（月，正整数） |
| `status` | draft / approved / retired | 同左 |
| `client` | 虚拟客户代号，只用 BANK-A、GRID-B、MFG-C | 同左 |
