# 缺口“怎么来的”与“去补”分流虚拟样例（六期 #2164）

依据总成 v3.5 6.3 缺口与补齐（A138、A192，走查 C3）与 6.0 第 3、4 条。每个样例文件开头 `---` 之间是缺口头部（YAML），正文是给人看的缺口说明；
评测题在 `knowledge/eval/gap_fill_routes.yaml`（GF-*），校验测试 `backend/tests/test_gap_fill_routes_eval.py`。

头部字段：layer 知识层；doc_type 条目类型（库里没有这条时为空）；red 影响章节里有无不能写；reasons 对账原因代码（none 没有 / stale 过时 / untrusted 不可信 / notfound 找不到）；
signals 触发信号与次数（acquisition.KIND_LABELS 的键）；how 页面“怎么来的”一句（= gap_board._origin 的输出）；tags 分类标签；fill_to 去补去向。

| 去补 fill_to | 缺口类型 | 去哪补 |
|---|---|---|
| experience 补经验 | 公司做法（gap_route.kind_of = practice） | 卡内口述或填写，知识建设与萃取 Agent 模式 J、K 整理 |
| basis 依据层 | 法规标准（kind_of = basis） | 知识运营 › 来源与采集 › 该缺口所在下发包那一行 |
| sample 样例 | 案例与样例（kind_of = case） | 投料箱，预填挂载位置 |
| define 需求未定义 | 状态“未定义” | 知识管理员“需求定义”卡 |
| endorse 待认可 | 实践层、勉强、原因只有“不可信” | 后补清单认可，不算阻塞（6.0 第 3 条） |

全部为虚拟素材（BANK-A、GRID-B、MFG-C）。目录以 `_` 开头，`kb-import` 批量导入跳过。
