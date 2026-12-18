"""六期 #1576 S13（总成 v3.5 附录 E 续，负责人 12-17 同意）：现场调研不出纪要，交接表改“访谈速记整理为要点”。"""
from pathlib import Path

MD = Path(__file__).resolve().parents[2] / "agents" / "roles" / "consultant-lead.md"


def test_handoff_row_uses_points_not_minutes() -> None:
    text = MD.read_text(encoding="utf-8")
    assert "访谈速记整理为要点 | 调研访谈 Agent" in text
    assert "资料清单、整理访谈纪要 |" not in text
