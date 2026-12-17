"""六期 #1588 O10（总成 v3.5 附录 E G11～G16、R1～R4、R8，负责人 12-17 同意）：kb-builder 按 v3.5 改口径。"""
from pathlib import Path

MD = Path(__file__).resolve().parents[2] / "agents" / "roles" / "kb-builder.md"


def _text() -> str:
    return MD.read_text(encoding="utf-8")


def _sec(start: str, end: str) -> str:
    text = _text()
    return text[text.index(start):text.index(end)]


def test_g11_strict_input_fixed_refusal() -> None:
    rules = _sec("**萃取的共同规则**", "# 工作模式与流程")
    assert "严格保护项目输入固定拒绝" in rules and "红线 5" in rules
    assert "严格保护项目输入，不萃取" in rules


def test_g12_deid_tool_not_sanitizer_agent() -> None:
    text = _text()
    assert "脱敏审查 Agent" not in text
    assert "| 知识条目卡 | 平台去标识（工具）→ 知识审核 |" in text
    assert "平台去标识（工具）→ 知识审核" in text.split("# 交接", 1)[1]


def test_g13_recognition_once() -> None:
    rules = _sec("**萃取的共同规则**", "# 工作模式与流程")
    assert "第三级审核" not in rules
    assert "去标识由平台自动完成，出例外才交知识管理员" in rules
    assert "公司做法、黄金样例、非公开来源基准数据三类" in rules and "认可一次" in rules
    assert "不是作者本人" in rules


def test_g14_expiry_exceptions_and_four_reasons() -> None:
    e = _sec("## 模式 E", "## 模式 F")
    assert "到期有异常清单" in e and "到期复审清单" not in e and "自动续期" in e
    for mode, end in (("## 模式 F", "## 模式 G"), ("## 模式 H", "## 模式 I")):
        sec = _sec(mode, end)
        assert "没有 / 过时 / 不可信 / 找不到" in sec, mode
        assert "（没有 / 过时 / 不可信）" not in sec, mode


def test_g15_whitelist_auto_dispatch() -> None:
    f = _sec("## 模式 F", "## 模式 G")
    assert "白名单内的来源由平台自动下发" in f
    assert "新来源、待法务、付费标准" in f
    assert "由知识管理员确认后才下发采集机" not in f
    assert "白名单内自动下发；新来源 / 待法务 / 付费标准 → 来源确认" in _sec("# 模式总览", "**萃取的共同规则**")


def test_g16_mode_d_no_template_improvement() -> None:
    d = _sec("## 模式 D", "## 模式 E")
    assert "| 模板改进 |" not in d and "修订模板" not in d
    assert "已由平台移交候选" in d and "模式 L" in d
    assert "常见坑、异议应答不送专家认可" in d
    assert "不送专家认可（D3）" in _text().split("# 交接", 1)[1]


def test_r1_mount_view_node_relation_strength() -> None:
    i = _sec("## 模式 I", "## 模式 J")
    assert "视角 + 节点 + 关系 + 强度" in i and "可多处挂" in i
    assert "视角 + 节点 + 关系 + 强度" in _sec("## 模式 B", "## 模式 C")
    card = _sec("# 输出规范：知识条目卡", "## 八个标签与置信度")
    assert "- 挂载：" in card and "视角" in card and "强度" in card


def test_r2_item_relations_with_reason() -> None:
    i = _sec("## 模式 I", "## 模式 J")
    assert "实施 / 佐证 / 细化 / 取代" in i and "条目关系" in i and "理由" in i
    card = _sec("# 输出规范：知识条目卡", "## 八个标签与置信度")
    assert "- 条目关系：" in card and "- 关联条目：" not in card


def test_r3_mode_m_view_node_mount() -> None:
    m = _sec("## 模式 M", "# 输出规范：知识条目卡")
    assert "视角节点挂点" in m and "不只新槽位" in m


def test_r4_mode_l_scoring_and_golden_formal_layer() -> None:
    l_sec = _sec("## 模式 L", "## 模式 M")
    assert "评分标准、黄金样例作为正式层起草" in l_sec
    assert "评分标准只出候选" in l_sec
    assert "节点编号只取自输入，不新造" in l_sec


def test_r8_four_layers_plus_industry_reference() -> None:
    text = _text()
    assert "依据、方法、实践、样例四层 + 行业参考" in text
    assert "层（依据 / 方法 / 实践）" not in text
    assert "依据 / 方法 / 实践 / 样例 / 行业参考" in _sec("## 模式 M", "# 输出规范：知识条目卡")
