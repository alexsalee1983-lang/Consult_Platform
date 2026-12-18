"""六期 #1576 S14（总成 v3.5 附录 E 续，负责人 12-17 同意）：调研产出“访谈纪要”改“访谈要点（进事实清单）”，自检问句不变。"""
from pathlib import Path

MD = Path(__file__).resolve().parents[2] / "agents" / "00_总体设计.md"


def test_research_output_is_points() -> None:
    row = next(ln for ln in MD.read_text(encoding="utf-8").splitlines() if ln.startswith("| 调研 | 调研访谈 |"))
    assert "访谈要点（进事实清单）" in row and "访谈纪要" not in row
    assert row.endswith("| 每个问题都能追溯到控制项或报告章节吗？ |")
