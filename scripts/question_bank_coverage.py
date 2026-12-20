"""题库覆盖率清单（总成 6.6 / 914：题库覆盖率 = 有槽位题的检查点占比）。只读 yaml。

用法：python scripts/question_bank_coverage.py [题库目录] [--gaps]
默认题库目录 knowledge/question_bank（样例）；正文在资料仓 Consult_Knowledge/question_bank。
同时报告通用题（不挂检查点）与选项级别和评分 1～5 级对不上的题。
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]


def analyse(bank_dir: Path) -> dict[str, dict]:
    catalog = yaml.safe_load((REPO / "knowledge/controls/v0.yaml").read_text(encoding="utf-8"))
    out: dict[str, dict] = {}
    for f in sorted(bank_dir.glob("*.yaml")):
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        prod = data["product"]
        cps = {f"{c['id']}.{cp['id']}": c["id"] for c in catalog["controls"]
               if c["product"] == prod for cp in c.get("checkpoints") or []}
        hit: set[str] = set()
        generic: list[str] = []
        levels: list[str] = []
        for q in data["questions"]:
            qc = [c for c in q.get("checkpoints") or [] if c in cps]
            if not qc:
                generic.append(q["id"])
            hit.update(qc)
            lv = [a["level"] for a in q.get("anchors") or []]
            if lv != list(range(1, len(lv) + 1)) or not 3 <= len(lv) <= 5:
                levels.append(q["id"])
        out[prod] = {"total": len(cps), "hit": len(hit), "questions": len(data["questions"]),
                     "gaps": sorted(set(cps) - hit), "generic": generic, "levels": levels}
    return out


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    bank = Path(args[0]) if args else REPO / "knowledge/question_bank"
    res = analyse(bank)
    print(f"题库目录：{bank}")
    for prod, r in res.items():
        pct = 100 * r["hit"] / r["total"] if r["total"] else 0
        print(f"{prod}: 检查点 {r['total']}，有题 {r['hit']}，覆盖率 {pct:.1f}%，题数 {r['questions']}，"
              f"通用题 {len(r['generic'])}，级别异常 {len(r['levels'])}")
        if "--gaps" in sys.argv:
            for g in r["gaps"]:
                print(f"  缺口 {g}")


if __name__ == "__main__":
    main()
