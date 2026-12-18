"""六期 #1576 S16（总成 v3.5 附录 E 续，负责人 12-17 同意）：差距分析输入改为访谈要点、事实清单、文档清单。"""
from pathlib import Path

MD = Path(__file__).resolve().parents[2] / "agents" / "roles" / "compliance-basis.md"


def test_gap_input_uses_points_and_fact_list() -> None:
    text = MD.read_text(encoding="utf-8")
    assert "调研证据（访谈要点、事实清单、文档清单）" in text
    assert "调研证据（访谈纪要" not in text
