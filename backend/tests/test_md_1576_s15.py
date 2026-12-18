"""六期 #1576 S15（总成 v3.5 附录 E 续，负责人本人 12-17 同意，影响所有 Agent）：证据示例与标准档可用材料改为访谈要点。"""
from pathlib import Path

MD = Path(__file__).resolve().parents[2] / "agents" / "01_公共规范.md"


def test_common_spec_uses_points() -> None:
    text = MD.read_text(encoding="utf-8")
    assert "访谈纪要" not in text
    assert "例如访谈要点 I-03-02、文档 D-12" in text
    assert "可以使用项目区里的访谈要点与速记和客户提供资料" in text
