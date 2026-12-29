"""总成里的每个验收编号（AC-xxx-NN）必须在后端测试或前端源码里至少出现一次。"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_AC = re.compile(r"AC-[a-z0-9]+-\d+")


def test_every_spec_ac_has_a_test() -> None:
    spec = (ROOT / "docs" / "平台整体设计总成.md").read_text(encoding="utf-8")
    wanted = set(_AC.findall(spec))
    assert wanted, "总成里没找到 AC 编号"
    found: set[str] = set()
    files = [p for p in Path(__file__).parent.rglob("*.py") if p != Path(__file__).resolve()]
    for base in (ROOT / "frontend" / "src",):
        files += [p for p in base.rglob("*") if p.is_file() and p.suffix in {".ts", ".tsx", ".js", ".jsx"}]
    for p in files:
        found |= set(_AC.findall(p.read_text(encoding="utf-8", errors="ignore")))
    missing = sorted(wanted - found)
    assert not missing, f"总成 AC 编号无测试标记：{missing}"
