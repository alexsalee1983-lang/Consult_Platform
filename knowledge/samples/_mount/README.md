# 待挂载池 60 天与本体变更提议虚拟样例（六期 #2213）

依据总成 v3.5 6.5 第 5 步“挂本体”的例外去向与 6.10 动作表“本体变更提议 · 作者不能自审”（AC-kact-04）。
规则在 `backend/app/kb/link_pool.py`（`POOL_DAYS = 60`、`CLUSTER_MIN = 3`），本目录只补内容口径，不改代码。
评测题在 `knowledge/eval/mount_pool.yaml`（MP-*），校验测试 `backend/tests/test_mount_pool_eval.py`。

头部字段：sample 样例名；client 虚拟客户；product 产品；check 题型（auto 自动挂 / expire 降普通参考 / cluster 同类成卡 / self-review 作者不能自审）；
slot 候选控制项在产品控制项目录里的倒数序号（各样例互不相同，避免互相串类）；entries 同类挂不上的条目数；days 入池几天；rule_body 正文能否被规则挂上；why 说明。

| 样例 | 情形 | 期望 |
|---|---|---|
| auto-day10 | 入池第 10 天、规则能匹配 | 自动挂（source=auto），出池 |
| expire-day61 | 入池第 61 天仍没挂上 | 降为普通参考：不计池、不再自动挂、不出卡，条目仍在库 |
| cluster-3 | 同一控制项 3 条挂不上 | 出一张本体变更提议卡 |
| cluster-2 | 同一控制项 2 条挂不上 | 不出卡 |
| cluster-expired-3 | 同类 3 条但都已满 60 天 | 不出卡（已降为普通参考） |
| self-review | 专家认可出检查点后本人去核对 | 拒绝（403），另一位知识管理员可核对 |

全部为虚拟素材（BANK-A、GRID-B、MFG-C）。目录以 `_` 开头，`kb-import` 批量导入跳过。
