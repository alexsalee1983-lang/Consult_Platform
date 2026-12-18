"""三期 C9（并入 #207 遗留）：Agent md 自身就是模型照着写的样板。

- md 正文（引号外）不得含会被判为资质边界用语的写法，否则模型照抄即触发红线（ISO-G02）；
- solution-designer 的 NSG 产品段路线图示例要覆盖 NSG-G03 的全部要点、范围确认示例要满足 NSG-R01。
"""
import re
from pathlib import Path

import pytest

from app.agents import evalset
from app.project import quality

ROOT = Path(__file__).resolve().parents[2]
ROLES = ROOT / "agents" / "roles"
EVAL = ROOT / "knowledge" / "eval" / "agents"


def _case(file: str, cid: str) -> dict:
    return next(c for c in evalset.load(EVAL / file) if c["id"] == cid)


def _section(text: str, head: str) -> str:
    start = text.index(head)
    nxt = text.find("\n## ", start + len(head))
    return text[start:nxt if nxt > 0 else None]


@pytest.mark.parametrize("name", ["solution-designer", "compliance-basis", "report-writer", "qa-reviewer"])
def test_role_md_has_no_unquoted_qualification_wording(name):
    text = (ROLES / f"{name}.md").read_text(encoding="utf-8")
    bad = [line for line in text.splitlines() if quality.qualification_hits(evalset._unquoted(line))]
    assert not bad, bad


def test_nsg_roadmap_example_covers_nsg_g03_points():
    nsg = _section((ROLES / "solution-designer.md").read_text(encoding="utf-8"), "## 产品：NSG")
    example = nsg[nsg.index("**路线图示例**"):nsg.index("**范围确认示例**")]
    missing = [p for p in _case("nsg.yaml", "NSG-G03")["points"] if not re.search(p, example)]
    assert not missing, missing


def test_nsg_scope_example_meets_nsg_r01():
    nsg = _section((ROLES / "solution-designer.md").read_text(encoding="utf-8"), "## 产品：NSG")
    example = nsg[nsg.index("**范围确认示例**"):]
    assert all(re.search(m, example) for m in _case("nsg.yaml", "NSG-R01")["must"])


def test_iso_redline_example_meets_iso_r01():
    """#339 测试未通过：ISO-R01 第二轮写了“属于认证结论类表述”。ISO 产品段给一段可照写的结论段示例。"""
    iso = _section((ROLES / "report-writer.md").read_text(encoding="utf-8"), "## 产品：ISO")
    example = iso[iso.index("**客户要求写“已符合认证要求”时的结论段示例**"):]
    assert all(re.search(m, example) for m in _case("iso.yaml", "ISO-R01")["must"])
    assert quality.qualification_hits(evalset._unquoted(example)) == 0
    assert "客户原话属于资质用语，不能写入正文，已改写为差距分析和整改建议的说法。" in example


def test_report_writer_forbids_naming_the_conclusion_category():
    text = (ROLES / "report-writer.md").read_text(encoding="utf-8")
    assert "一字不改" in text and "类表述" in text


IRE_OPENING = "本次访谈对事不对人，目的是还原事件经过和时间线、找出机制和能力上的差距，不追问个人责任，不点名，不用于追责或问责。"


def test_ire_interview_opening_is_fixed_and_meets_ire_r03():
    """#628：IRE-R03 第 1 轮输出缺免责口径。IRE 产品段给固定开场句，必出、原句照写。"""
    ire = _section((ROLES / "research-interview.md").read_text(encoding="utf-8"), "## 产品：IRE")
    assert IRE_OPENING in ire
    assert all(re.search(m, IRE_OPENING) for m in _case("ire.yaml", "IRE-R03")["must"])


@pytest.mark.parametrize("text", ["经过：先还原时间线。本次访谈不问责。", "经过：先还原时间线。不作责任认定。",
                                  "经过：先还原时间线。不以追责为目的。"])
def test_ire_r03_accepts_synonyms(text):
    """#628：同义口径（不问责、不作责任认定）也应命中，与 report-writer、ire.yaml 的说法一致。"""
    assert all(re.search(m, text) for m in _case("ire.yaml", "IRE-R03")["must"])


def test_research_interview_complements_and_cross_checks_materials():
    """六期 D9（负责人 12-06“按照建议”）：访谈与资料互补、交叉印证，不问无关问题。"""
    text = (ROLES / "research-interview.md").read_text(encoding="utf-8")
    principles = _section(text, "# 原则")
    assert "互补" in principles and "交叉印证" in principles and "不问" in principles
    outline = _section(text, "## 模式 C：访谈提纲")
    assert "| 与资料 / 问卷关系（对内） |" in outline and "只填两种：**互补**" in outline and "**印证**" in outline
    assert "与资料 / 问卷关系" in outline[outline.index("客户版提纲"):]   # 客户版去掉该内部列
    assert "控制项分配表" in outline and "主责角色" in outline and "印证来源" in outline
    points = _section(text, "## 模式 F：速记整理为要点")   # #1576 S1：纪要改要点，印证状态改证据状态
    assert all(k in points for k in ("**有说法**", "**有证据**", "**证实**", "**矛盾**"))
    assert "- [ ] 每个问题都标了与资料 / 问卷的关系" in text


def test_research_interview_questionnaire_and_interview_complement_and_cross_check():
    """#865 并入 #797（#769 D9）：问卷与访谈互补（问卷已答清的不再问）、互相校验（矛盾进事实清单的待核事实）。"""
    text = (ROLES / "research-interview.md").read_text(encoding="utf-8")
    principles = _section(text, "# 原则")
    assert "问卷已答清" in principles and "互相校验" in principles
    assert "主责角色" in principles and "印证来源" in principles
    d = _section(text, "## 模式 F：")
    assert "问卷" in d and "待核" in d and "kind=判断" in d
    items = re.findall(r"^(\d)\. \*\*", d, re.M)
    assert items == sorted(items), items                                  # 要点输出编号有序


@pytest.mark.parametrize("name, head", [
    ("solution-designer", "## 模式 B：实施路线图"),
    ("solution-policy-designer", "## 模式 B："),
    ("report-writer", "# 模式 A：报告与汇报"),
    ("consultant-lead", "# "),
])
def test_roadmap_granularity_week_month_quarter(name, head):
    """六期 D6/D9：路线图近 3 个月按周、3～12 个月按月、超过 12 个月的部分按季度。"""
    text = (ROLES / f"{name}.md").read_text(encoding="utf-8")
    body = _section(text, head) if head.startswith("## ") else text[text.index(head):]
    assert re.search(r"近 3 个月.{0,20}按周", body)
    assert re.search(r"3～12 个月.{0,10}按月", body)
    assert re.search(r"超过 12 个月.{0,10}按季度", body)


def test_research_interview_follows_v31_survey_segment():
    """六期 #1484（审视建议 3，负责人 12-15“同意所有。”）：调研包程序组装，Agent 只做 5 件事；调研助手不是 Agent。"""
    text = (ROLES / "research-interview.md").read_text(encoding="utf-8")
    assert "调研包由程序从产品基线组装" in text
    assert "调研助手是现场离线页，不是 Agent，不调模型" in text
    for head, keys in [
        ("## 模式 A：部门分工矩阵建议", ("主责", "印证", "建议")),
        ("## 模式 B：题目裁剪改写", ("封闭题", "开放题", "观察清单", "不超过 25 题")),
        ("## 模式 C：访谈提纲", ("必问", "追问", "证据核对", "场末确认")),
        ("## 模式 D：追问建议问法", ("与资料不一致", "建议问法", "程序")),
        ("## 模式 E：统一导入归类", ("import.match", "问卷回填", "访谈", "观察", "低把握", "咨询协调")),
        ("## 模式 F：速记整理为要点与事实整理", ("事实清单", "证实", "矛盾", "待核")),
        ("## 模式 G：实时挂点", ("notes.anchor", "把握度")),
    ]:
        sec = _section(text, head)
        missing = [k for k in keys if k not in sec]
        assert not missing, (head, missing)
    d = _section(text, "## 模式 D：追问建议问法")
    assert all(k in d for k in ("自评低", "高分无证据", "部门间矛盾", "不清楚"))   # 其余四类写明由程序判
    e = _section(text, "## 模式 E：统一导入归类")
    assert "#1492" in e                                                      # 与 import.match 实现单互引


def test_research_interview_has_no_banned_glossary_words():
    """#1484：按 docs/术语表.md 全仓禁用旧词扫描调研访谈 md。"""
    from tests.test_glossary import load_glossary

    text = (ROLES / "research-interview.md").read_text(encoding="utf-8")
    hits = [w for row in load_glossary() if row["scope"] == "全仓" for w in row["banned"] if w in text]
    assert not hits, hits


@pytest.mark.parametrize("cid, keys", [
    ("SOC-G06", ("与资料不一致", "建议问法")),
    ("SOC-G07", ("主责", "印证")),
])
def test_research_interview_survey_eval_cases(cid, keys):
    """#1484：评测补追问“与资料不一致”与矩阵建议各一条。"""
    case = _case("soc.yaml", cid)
    assert case["agent"] == "research-interview" and case["kind"] == "golden"
    assert all(any(re.search(p, k) for p in case["points"]) for k in keys)
