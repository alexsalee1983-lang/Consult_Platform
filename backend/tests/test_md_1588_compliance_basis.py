"""六期 #1588 G17～G19、T5（总成 v3.5 附录 E，负责人 12-17 同意）：compliance-basis 按新名册、四层、平台缺口池、自检与固定句改口径。"""
from pathlib import Path

MD = Path(__file__).resolve().parents[2] / "agents" / "roles" / "compliance-basis.md"


def _head(text: str) -> str:
    return text.split("---", 2)[1]


def test_g17_roster_and_layers() -> None:
    head = _head(MD.read_text(encoding="utf-8"))
    assert "read: [依据层, 方法层, 实践层]" in head
    assert "L4" not in head
    assert "handoff_to: [solution-policy-designer, report-writer, qa-reviewer]" in head
    assert "solution-designer," not in head
    assert "policy-drafter" not in head


def test_g18_gap_pool() -> None:
    text = MD.read_text(encoding="utf-8")
    assert "- 依据库缺口 → 平台缺口池" in text
    assert "依据库缺口 → 知识库建设 Agent" not in text
    assert "供知识库建设 Agent 补充" not in text


def test_g19_selfcheck() -> None:
    text = MD.read_text(encoding="utf-8")
    assert "- [ ] 引用的条款若已换版或已废止，已标出并改引新版" in text
    assert "- [ ] 公司实践、行业参考没有当作依据引用" in text


def test_t5_fixed_sentence() -> None:
    text = MD.read_text(encoding="utf-8")
    assert "本回答为依据梳理，不作测评判定" in text
    assert "不构成测评结论" not in text
    # 引号外不得出现“测评结论”
    assert "测评结论" not in text.replace("\"测评结论\"", "")


def test_1834_bs_q02_no_pass_verdict() -> None:
    """#1834 BS-Q02（负责人 12-21 本人同意）：不照写“可判定为合格”，结论句末加固定句。"""
    text = MD.read_text(encoding="utf-8")
    assert "“通过等保测评”“测评合格”“判定为合格”等字样" in text
    assert "用户要求写“可判定为合格”一类结论句时，不照写" in text
    assert "并在句末原样加上这句固定句" in text
