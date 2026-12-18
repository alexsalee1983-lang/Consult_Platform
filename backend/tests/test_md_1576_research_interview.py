"""六期 #1576 S1～S8（总成 v3.5 附录 E 续，负责人本人 12-17 同意）：调研访谈 Agent 现场调研不出纪要，
速记 → 要点 → 事实清单；实时挂点 notes.anchor；提纲随取证矩阵刷新；严格档只记题卡与检查点。"""
from pathlib import Path

MD = Path(__file__).resolve().parents[2] / "agents" / "roles" / "research-interview.md"
TEXT = MD.read_text(encoding="utf-8")
BODY = TEXT.split("\n---\n", 1)[1]          # 去掉 frontmatter（版本说明里会出现旧词）


def _section(head: str) -> str:
    start = TEXT.index(head)
    nxt = TEXT.find("\n## ", start + len(head))
    return TEXT[start:nxt if nxt > 0 else None]


def test_s1_mode_d_points_not_minutes() -> None:
    d = _section("## 模式 D：速记整理为要点（标准保护）")
    assert all(k in d for k in ("现状事实", "证据线索", "疑似差距", "待追问·转其他部门", "敏感措辞"))
    assert "证实 / 推翻 / 部分 / 需补证" in d and "≤80 字" in d and "来源速记编号" in d
    assert "不再输出纪要正文" in d and "**客户诉求和痛点**" not in d
    assert "访谈纪要整理" not in BODY and "客户诉求和痛点 →" not in BODY


def test_s2_cross_session_merge() -> None:
    d = _section("## 模式 D：")
    assert "跨场次合并" in d and "证据状态取高" in d and "互相链接" in d and "不替客户选边" in d


def test_s3_live_anchor() -> None:
    f = _section("## 模式 F：实时挂点")
    assert "notes.anchor" in f and "把握度" in f and "只出建议" in f
    assert "严格保护项目" in f and "离线" in f and "不调用" in f


def test_s4_evidence_numbering_and_collect() -> None:
    d = _section("## 模式 D：")
    assert "I-场次序号-要点序号" in d and "I-访谈序号" not in BODY
    assert "需补证" in d and "回收台账" in d and "**待补证据**" not in d


def test_s5_sensitive_wording_to_stance() -> None:
    d = _section("## 模式 D：")
    assert "项目口径" in d and "不进要点" in d and "敏感表态" not in BODY


def test_s6_outline_refresh_by_matrix() -> None:
    c = _section("## 模式 C：访谈提纲")
    assert "取证矩阵" in c and "顾问改过的题保留" in c
    assert all(k in c for k in ("**未取证**", "**有说法无证据**", "**矛盾**", "**已证实**", "本场先确认"))


def test_s7_checklist_on_points() -> None:
    checks = TEXT[TEXT.index("# 自检清单"):TEXT.index("# 边界与禁止")]
    assert "纪要" not in checks.replace("没有输出纪要正文", "")
    assert "不录音、不转写" in checks and "24 小时" not in BODY


def test_s8_strict_tier_no_shorthand_text() -> None:
    d2 = _section("## 模式 D2：")
    assert "不收速记文字" in d2 and "题卡四键" in d2 and "去标识摘要卡回流" in d2
