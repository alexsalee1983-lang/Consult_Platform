"""六期 #1576 S9～S12（总成 v3.5 附录 E 续，负责人本人 12-17 同意）：咨询协调 Agent 纪要只限客户会、速记标签两套、
交接表改“访谈速记整理为要点”、调研周报取每日进度摘要、导入归类的调研记录含离线记录表。"""
from pathlib import Path

MD = Path(__file__).resolve().parents[2] / "agents" / "roles" / "consult-coordinator.md"


def _section(text: str, head: str) -> str:
    start = text.index(head)
    nxt = text.find("\n## ", start + len(head))
    return text[start:nxt if nxt > 0 else None]


def test_s9_minutes_only_for_client_meetings() -> None:
    e = _section(MD.read_text(encoding="utf-8"), "## 模式 E：")
    assert "只限客户会" in e
    assert all(m in e for m in ("启动会", "中期会", "方案会", "结项会", "月度例会"))
    assert "现场调研场次" in e and "不出纪要" in e and "含内部纪要" in e and "不给回流去向建议" in e


def test_s10_two_tag_sets() -> None:
    e = _section(MD.read_text(encoding="utf-8"), "## 模式 E：")
    assert "客户意见 / 决定 / 行动项 / 风险 / 敏感措辞" in e
    assert all(k in e for k in ("现状事实", "证据线索", "疑似差距", "待追问·转其他部门"))
    assert "由调研访谈 Agent 处理" in e


def test_s11_handoff_row() -> None:
    text = MD.read_text(encoding="utf-8")
    assert "| 访谈提纲、调研问卷、资料清单、访谈速记整理为要点 | 调研访谈 Agent | 转交 |" in text
    assert "资料清单、整理访谈纪要 |" not in text


def test_s12_weekly_from_daily_digest_and_import_match() -> None:
    text = MD.read_text(encoding="utf-8")
    b = text[text.index("## 模式 B：周报"):text.index("## 模式 C：")]
    assert "调研周报" in b and "今日进度摘要" in b and "不重新起草" in b
    assert "离线记录表" in text and "只从现场调研“回收”页签导入" in text
