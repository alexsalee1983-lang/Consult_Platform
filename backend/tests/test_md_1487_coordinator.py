"""六期 C30（#1487，审视 PR #1481 建议 4②③、建议 5；#1543 差异清单 C1～C10，负责人 12-15“同意所有”、12-17“全部按建议”）：
咨询协调 md 补合同验收映射、延期只写客户确认文字、清 WBS / 人力规模 / 阶段确认单旧口径。"""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
MD = ROOT / "agents" / "roles" / "consult-coordinator.md"
EVAL = ROOT / "knowledge" / "eval" / "agents" / "coord.yaml"


def _text() -> str:
    return MD.read_text(encoding="utf-8")


def _section(text: str, head: str) -> str:
    start = text.index(head)
    nxt = text.find("\n## ", start + len(head))
    nxt2 = text.find("\n# ", start + len(head))
    ends = [n for n in (nxt, nxt2) if n > 0]
    return text[start:min(ends) if ends else None]


def test_old_wording_gone() -> None:
    text = _text()
    for bad in ("WBS", "4～5 人", "3～6 个月", "阶段确认单", "阶段确认", "交付顾问", "咨询师"):
        assert bad not in text, bad


def test_role_is_project_coordination_first() -> None:
    assert "项目协调为主" in _section(_text(), "# 角色")


def test_contract_acceptance_mapping_mode() -> None:
    g = _section(_text(), "## 模式 G：")
    for k in ("合同验收条款", "付款节点", "关口 ①", "关口 ②", "关口 ③", "可选关口", "立项全景", "原文条款号"):
        assert k in g, k
    assert "不自判" in g


def test_mode_a_no_staffing_estimate() -> None:
    a = _section(_text(), "## 模式 A：")
    assert "起止日" in a and "里程碑" in a and "会议" in a and "不估人力" in a


def test_mode_c_gate_conditions_not_self_judged() -> None:
    c = _section(_text(), "## 模式 C：")
    assert "范围与计划确认单" in c
    assert all(k in c for k in ("关口 ①", "关口 ②", "关口 ③", "未满足项", "不自判"))


def test_mode_d_delay_by_program_and_resign() -> None:
    d = _section(_text(), "## 模式 D：")
    assert "整体顺延 / 压缩后续" in d and "由程序计算" in d
    assert "客户确认文字" in d and "变更登记" in d
    assert "补签" in d and "需更新" in d


def test_c1_c4_c6_c8_c9_c10() -> None:
    text = _text()
    assert "仅合同要求" in _section(text, "## 模式 B：")                  # C1
    assert "不自拟" in _section(text, "## 模式 E：")                      # C4
    assert "方案会表决结果回写" in text                                    # C6
    h = _section(text, "## 模式 H：")                                    # C8
    assert "台账行号" in h and "不代发" in h
    assert "签 / 审 / 看 / 免" in text                                    # C9
    s4 = _section(text, "# 第 4 步")                                      # C10
    assert "签、审级" in s4 and "看、免" in s4


def test_eval_has_contract_mapping_case_and_no_stage_form() -> None:
    raw = EVAL.read_text(encoding="utf-8")
    assert "阶段确认单" not in raw
    cases = yaml.safe_load(raw)
    hit = [c for c in cases if "合同验收" in c["prompt"]]
    assert hit and any("关口" in "".join(c.get("points") or []) for c in hit)
