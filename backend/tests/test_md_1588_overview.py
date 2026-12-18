"""六期 #1588 G20、G21（总成 v3.5 附录 E，负责人 12-17 同意）：00_总体设计 知识侧按 2.9 + 6.5 重写。"""
from pathlib import Path

MD = Path(__file__).resolve().parents[2] / "agents" / "00_总体设计.md"


def _text() -> str:
    return MD.read_text(encoding="utf-8")


def test_g21_principle_4_pipeline() -> None:
    text = _text()
    assert "只能经过平台入库流水线（程序门禁 + 审核 Agent + 分层抽检；三类内容专家认可）" in text
    assert "知识库建设 Agent → 脱敏审查 Agent → 专家审批" not in text


def test_g20_knowledge_side_rewritten() -> None:
    text = _text()
    assert "采集 → 初筛 → 建设 → 审核先审 → 分层发布 / 抽检" in text
    assert "kb-collector.md" in text
    assert "kb-reviewer.md" in text
    assert "知识采集" in text and "知识审核" in text
    assert "知识库建设 Agent ──▶ 脱敏审查 Agent" not in text
    assert "名册外保留：脱敏审查（sanitizer.md）" in text
    assert "去标识工具内的模型复查" in text and "不计入名册" in text
    assert "| 2 | 脱敏审查 |" not in text
