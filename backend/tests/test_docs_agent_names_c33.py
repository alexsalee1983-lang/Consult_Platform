"""六期 C33（#1494）：现行设计文档的 Agent 名按术语表 T15 名册回刷；产品基线候选口径统一为“移交候选”。

历史记录类文档（决策记录、一至三期计划、收敛对接说明、审视与覆盖核对、术语表与总成的新旧对照）保留旧名不扫。
"""

from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"

# 现行文档里不得再作 Agent 名出现的旧名（术语表 T15 禁用列）
OLD_AGENT = ("报告与汇报 Agent", "知识库建设 Agent", "咨询师 Agent", "项目交付管理 Agent",
             "方案设计 Agent", "制度起草 Agent", "脱敏审查 Agent")
HISTORY = {"决策记录.md", "开发计划.md", "二期开发计划.md", "三期开发计划.md", "术语表.md",
           "平台整体设计总成.md", "页面与前后端清单-v3.2.md", "工作项编号.md"}
HISTORY_PREFIX = ("Agent收敛对接说明", "Agent规划审视", "覆盖核对")


def _live_docs() -> list[Path]:
    return [p for p in sorted(DOCS.glob("*.md"))
            if p.name not in HISTORY and not p.name.startswith(HISTORY_PREFIX)]


def test_live_docs_have_no_old_agent_names() -> None:
    hits = [f"{p.name}:{i} {w}" for p in _live_docs()
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            for w in OLD_AGENT if w in line]
    assert not hits, f"现行文档仍有旧 Agent 名：{hits[:20]}"


def test_agent_plan_uses_roster_names_in_tables() -> None:
    # 文首“Agent 名回刷”说明行列出新旧对照，不扫
    lines = (DOCS / "Agent组开发项目方案.md").read_text(encoding="utf-8").splitlines()
    text = "\n".join(line for line in lines if not line.startswith("> Agent 名回刷"))
    for old in ("报告与汇报", "项目交付管理", "R（知识库建设）", "R（脱敏审查）", "方案设计（"):
        assert old not in text, f"Agent组开发项目方案仍有旧名：{old}"
    assert not re.search(r"\| (方案设计|制度起草)( → [^|]+)? \|", text), "交付件表负责 Agent 列仍为旧名"
    arch = (DOCS / "4A架构设计.md").read_text(encoding="utf-8")
    assert "| 报告与汇报 |" not in arch


def test_baseline_candidate_handover_consistent() -> None:
    total = (DOCS / "平台整体设计总成.md").read_text(encoding="utf-8")
    b3 = next(line for line in total.splitlines() if line.startswith("| B3 "))
    assert "移交候选" in b3 and "不进投料箱" in b3
    assert "去标识" in b3 and "投料箱误投" in b3, "B3 须写明误投投料箱的模板走去标识后识别移交"
    plan = (DOCS / "调研与数据同步优化方案.md").read_text(encoding="utf-8")
    assert "投料箱不存模板" in plan and "移交" in plan
