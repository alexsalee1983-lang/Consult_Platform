"""#2323：总成附录 F.10 每个验收用例编号至少在一个测试里原样出现（防漏）。

也可直接运行看覆盖率：`python tests/test_f10_ac_coverage.py`（backend 目录下）。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "平台整体设计总成.md"
TEST_GLOBS = (("backend/tests", "*.py"), ("frontend/src", "*.test.jsx"), ("frontend/src", "*.test.js"))


def f10_ids() -> list[str]:
    text = DOC.read_text(encoding="utf-8")
    start = text.index("### F.10")
    end = text.index("### F.11", start)
    return sorted(set(re.findall(r"^\| (AC-[A-Za-z0-9-]+?-\d+) \|", text[start:end], re.M)))


def missing_ids() -> tuple[list[str], list[str]]:
    me = Path(__file__).resolve()
    blob = "\n".join(
        f.read_text(encoding="utf-8", errors="ignore")
        for d, pat in TEST_GLOBS
        for f in (ROOT / d).rglob(pat)
        if f.resolve() != me and "node_modules" not in f.parts
    )
    ids = f10_ids()
    return ids, [i for i in ids if not re.search(re.escape(i) + r"(?!\d)", blob)]


def test_f10_ids_parsed() -> None:
    ids = f10_ids()
    assert len(ids) >= 200 and "AC-p59-onsite-01" in ids and "AC-kpano-01" in ids


def test_every_f10_id_appears_in_a_test() -> None:
    ids, missing = missing_ids()
    assert not missing, f"F.10 编号覆盖 {len(ids) - len(missing)}/{len(ids)}，缺：{' '.join(missing)}"


if __name__ == "__main__":
    all_ids, miss = missing_ids()
    print(f"F.10 编号覆盖率 {len(all_ids) - len(miss)}/{len(all_ids)} = {(len(all_ids) - len(miss)) / len(all_ids):.1%}")
    if miss:
        print("缺：" + " ".join(miss))
