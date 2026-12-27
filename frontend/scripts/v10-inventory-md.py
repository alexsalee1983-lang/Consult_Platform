"""把 v10-inventory.cjs 的 json 转成 docs/v10元素清单.md（六期 v10 对齐第 1 步）。"""
import json
import sys

src, out = sys.argv[1], sys.argv[2]
d = json.load(open(src, encoding="utf-8"))
R = {"gw": "顾问", "pm": "项目经理", "ex": "知识专家", "km": "知识管理员", "ld": "部门负责人", "sa": "系统管理员", "au": "审计员"}
L = [
    "# v10 元素清单（60-全平台规划设计演示-v10.html 渲染后抽取）",
    "",
    "> 负责人 2026-12-22 同意“严格按 v10 对齐”六步，本文为第 1 步产物，是第 2 步逐页对照和第 5 步 CI 断言的依据。",
    "> 生成：`node frontend/scripts/v10-inventory.cjs design/screens/60-全平台规划设计演示-v10.html v10inv.json && python frontend/scripts/v10-inventory-md.py v10inv.json docs/v10元素清单.md`，不手改。",
    "> 口径：按 7 个演示身份 × 47 页 × 页签真渲染，同一页签各身份可见元素取并集；按钮后 `⟶ →页面#页签` 为去向，`fn:` 为弹框或动作，`提示` 为演示提示；卡片里的虚拟数据只作结构参照，对照时比结构（区块、按钮、去向、页签），不比具体数字。",
    "",
    f"共 {len(d['pages'])} 页、{len(d['inv'])} 个页面/页签组合。",
    "",
]
for k, v in d["inv"].items():
    L.append(f"## {k}")
    L.append(f"- 身份：{'、'.join(R.get(r, r) for r in v['roles'])}；标题：{' / '.join(v['h1'])}；图表 {v['charts']}")
    if v["segs"]:
        L.append("- 切换：" + "；".join(v["segs"]))
    if v["panels"]:
        L.append("- 区块：" + "；".join(v["panels"]))
    for t in v["tables"]:
        L.append("- 表头：" + t)
    if v["buttons"]:
        L.append("- 按钮与链接：")
        L += [f"  - {b}" for b in v["buttons"]]
    L.append("")
open(out, "w", encoding="utf-8", newline="\n").write("\n".join(L))
