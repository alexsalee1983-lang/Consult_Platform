"""SOC 搬进配置（二期 A2，“只搬不改”）：products/soc.yaml 渲染出来的一期三步必须和一期写在代码里的完全一致。

下面的常量是一期 runs.py 里的原文（v1.0），只用于核对，改配置时这里不跟着改——要改提示词就是改行为，需另行验收。
"""
from __future__ import annotations

import pytest

from app import seed
from app.products import config
from app.project import runs

OLD_STEPS = [("facts", 3, "research-interview", "D3", "整理事实清单"),
             ("gap", 4, "compliance-basis", "", "差距分析"),
             ("draft", 4, "report-writer", "D4", "现状评估报告初稿")]   # 四期 D4 前移（负责人 2026-11-25）：原第 7 步
OLD_QUERIES = {"facts": "SOC 运营现状 事实 调研", "gap": "SOC 能力 差距分析 等保 基线", "draft": "SOC 现状评估报告 差距 建议"}
OLD_INSTRUCTIONS = {
    "facts": "任务：交付链第 3 步。根据下面的本项目证据，整理 D3 事实清单：按 SOC 能力域（组织与人员、流程、"
             "技术平台与数据源、度量与改进等）分章列出已确认的事实，每条带证据编号；另起一章列“待补证据与矛盾点”。"
             "只写证据里有的事实，不推测现状。",
    "gap": "任务：交付链第 4 步。以下面的 D3 事实清单为输入，对照评估基线（SOC 能力框架、等保 2.0、行业要求，"
           "依据只能来自知识库检索结果，没有的标【依据待核实】）做差距分析：输出差距分析表（能力项、现状、要求与依据、"
           "差距、证据充分性）、业务影响 TOP 5、依据库缺口。证据不足的项列出来并发“证据不足”确认卡。"
           "用“差距分析、符合性初判”的说法，不出具测评或认证结论。",
    "draft": "任务：交付链第 7 步。根据下面的差距分析和 D3 事实清单，起草 D4 现状评估报告初稿：评估范围与方法、"
             "现状概述、主要差距与业务影响、依据说明、后续建议方向。结论必须来自差距分析，并标注证据编号和依据；"
             "这是初稿，供顾问审核署名，不写最终结论口吻。D4 是交给客户的报告：不写内部工作内容（差距编号 G-xx、"
             "差距分析表原样照搬、确认卡、“测试”“内部”等字样），差距分析的结论改写成报告语言。",
}
# 一期之后经验收的提示词改动：（步骤，原文片段，新片段）。改提示词要在这里登记，其余文字仍须与一期一致。
CHANGES = [
    # 二期 A10（负责人 2026-11-16 同意）：差距分析按能力域、带影响和可能性，出成熟度初判表；D4 单列成熟度初判一章
    ("gap", "输出差距分析表（能力项、现状、要求与依据、差距、证据充分性）",
     "按能力域（组织与人员、流程、技术平台与数据源、度量与改进）输出差距分析表（能力域、能力项、现状、要求与依据、"
     "差距、证据充分性、影响和可能性各按高 / 中 / 低）、按能力域的成熟度初判表（现状、目标各 1～5 分，带依据）"),
    ("draft", "差距分析的结论改写成报告语言。",
     "差距分析的结论改写成报告语言。单列一章“成熟度初判”，照差距分析的成熟度初判表写一张表（表头：能力域 | "
     "现状（1～5） | 目标（1～5） | 依据），顾问审核时直接改分数，签署后驾驶舱以这张表为准；称“成熟度初判”，"
     "不写成等级结论。"),
    # 四期 D4（负责人 2026-11-25 同意）：D4 起草前移到差距分析之后，发现表经顾问确认后起草
    ("draft", "任务：交付链第 7 步。根据下面",
     "任务：交付链第 4 步。差距分析之后、发现表经顾问确认后起草，此时还没有方案设计。根据下面"),
    # 四期 #461（负责人 11-25 同意“四格演练+就绪度总表”主线）：D3 配了大纲，快照自动在任务说明末尾加章节提示
    ("facts", "只写证据里有的事实，不推测现状。",
     "只写证据里有的事实，不推测现状。\nD3 必须包含这些章节（按这个顺序，章节标题保留这些字样，可在章下细分）："
     "组织与人员、流程、技术平台与数据源、度量与改进、待补证据与矛盾点。"),
]


def _expected() -> dict[str, str]:
    out = dict(OLD_INSTRUCTIONS)
    for key, old, new in CHANGES:
        assert out[key].count(old) == 1
        out[key] = out[key].replace(old, new)
    return out


def test_soc_chain_unchanged() -> None:
    """一期的 3→4→7 三步原样保留；A5 补的步骤（第 5、6 步和第 7 步 D5、D7、D8）另行验收，这里只核对位置。"""
    chain = [s for s in runs.chain_of(config.compose_codes("SOC")) if s.key in OLD_QUERIES]
    assert [s.key for s in runs.chain_of(config.compose_codes("SOC"))] == [
        "facts", "gap", "draft", "design", "design_doc", "policy", "roadmap", "briefing"]   # 五期 A68：D6 排到 D5 之后
    assert [(s.key, s.number, s.agent, s.deliverable, s.name) for s in chain] == OLD_STEPS
    assert {s.key: s.instruction for s in chain} == _expected()
    assert {s.key: s.query for s in chain} == OLD_QUERIES
    assert {s.key: f"第 {s.number} 步 {s.name}" for s in chain} == {"facts": "第 3 步 整理事实清单", "gap": "第 4 步 差距分析", "draft": "第 4 步 现状评估报告初稿"}
    assert [s.inputs for s in chain] == [("evidence",), ("D3",), ("run:gap", "D3")]


def test_soc_deliverables_match_seed() -> None:
    prod = config.product("SOC")
    assert prod.name == "SOC 运营体系设计"
    assert [d.code for d in prod.deliverables] == [f"D{i + 1}" for i in range(8)]
    assert [d.title for d in prod.deliverables] == seed.DELIVERABLES


def test_broken_catalog_blocks_runs(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    (tmp_path / "products").mkdir()
    (tmp_path / "products" / "soc.yaml").write_text("code: [", encoding="utf-8")
    monkeypatch.setattr(get_settings(), "catalog_dir", str(tmp_path))
    with pytest.raises(config.CatalogError):
        config.compose_codes("SOC")


def test_soc_bank_basis_slots_program_verifiable() -> None:
    """#855：SOC × 银行 × CN 依据层槽位只收 SRC（平台原文核验即可变绿）；REF 要专家认可，不放进依据层槽位。"""
    import yaml

    doc = yaml.safe_load((config.catalog_dir() / "products" / "soc.yaml").read_text(encoding="utf-8"))
    slots = [s for step in doc["chain"] for s in step.get("slots") or ()
             if s.get("layer") == "依据" and "银行" in (s.get("scope") or {}).get("industries", ())]
    assert len(slots) == 3 and all(s["type"] == "SRC" for s in slots), [(s["id"], s["type"]) for s in slots]
