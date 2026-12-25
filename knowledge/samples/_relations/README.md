# 条目关系与换版、待认可示范样例（六期 #2177，总成 6.9 第 4 条、6.7、6.0 第 3 条）

全部为虚拟示范条目，正式入库前须专家改写或替换。目录以 `_` 开头，导入 `knowledge/samples` 时跳过，须单独导入：

    python -m app.cli kb-import knowledge/samples/_relations --as <知识专家> --submit                 # 4 条公开示范条目，含关系
    python -m app.cli kb-import knowledge/samples/_relations/_pending --as <知识专家> --ai-baseline   # 待认可条目（source_type: expert）

经知识审核通过并发布后，跑 `python -m app.cli kb-eval knowledge/eval/samples.yaml`，看 R001～R008。

| 文件 | 关系 | 对方 |
|---|---|---|
| `evt-grading-gbt-2023.md` | 取代 | `evt-grading-gbz-2007`（`ref_status: superseded`，已换版） |
| `soc-alert-grading-practice-note.md` | 佐证 | `soc-alert-grading`（`knowledge/samples/`） |
| `soc-night-escalation-sla.md` | 细化 | `soc-night-duty`（`knowledge/samples/`） |
| `_pending/ot-alert-night-practice.md` | —（实践层，待认可） | — |

佐证、细化的对方在 `knowledge/samples/` 顶层，须先导入顶层示范条目再导入本目录，否则关系写不上（导入结果会提示“未写入”）。
