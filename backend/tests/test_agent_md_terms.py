"""六期 C32（#1491）：Agent 审视建议 10——停用 md 冻结、00_总体设计按 9 个 Agent 重写、agents/ 按术语表清旧词。

- 扫 agents/ 下全部 md（已停用的 4 个与 sanitizer 除外）：不得出现术语表“全仓”范围的禁用旧词。
- 已停用的 md（= roster.ALIASES 的旧代号）frontmatter 写 status: 已停用，只供追溯。
- 00_总体设计.md 的名册表与 roster.NINE 逐行一致（代号、名称、所在区），并写明“调研助手不是 Agent”。
"""

from __future__ import annotations

from pathlib import Path

from app.agents import roster
from app.agents.registry import _split_frontmatter
from tests.test_glossary import load_glossary

AGENTS = Path(__file__).resolve().parents[2] / "agents"
DEPRECATED = set(roster.ALIASES)                       # consultant-lead、delivery-pm、solution-designer、policy-drafter
SKIP = DEPRECATED | set(roster.TOOL_LAYER)             # sanitizer 为工具层 deid.check 内的模型复查，另单清理
ALLOW = ("客户项目负责人",)                             # 术语表 T10：客户方职务不在禁用之列
ZONE = {roster.DELIVERY: "交付侧", roster.KNOWLEDGE: "知识侧", roster.COLLECTOR: "采集"}


def _banned() -> list[str]:
    return sorted({b for r in load_glossary() if r["scope"] == "全仓" for b in r["banned"]}, key=len, reverse=True)  # type: ignore[union-attr]


def test_agent_md_use_glossary_terms() -> None:
    words = _banned()
    hits = []
    for p in sorted(AGENTS.rglob("*.md")):
        if p.stem in SKIP:
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            s = line
            for a in ALLOW:
                s = s.replace(a, "")
            hits += [f"{p.relative_to(AGENTS).as_posix()}:{i} {w}" for w in words if w in s]
    assert not hits, f"agents/ 仍有术语表禁用旧词：{hits[:30]}"


def test_deprecated_md_frozen() -> None:
    for code in sorted(DEPRECATED):
        meta, _ = _split_frontmatter((AGENTS / "roles" / f"{code}.md").read_text(encoding="utf-8"))
        status = str(meta.get("status") or "")
        assert "已停用" in status and "只供追溯" in status, f"{code}.md 未标已停用"
        assert roster.ALIASES[code] in status, f"{code}.md 未写取代它的 Agent"


def _roster_rows() -> list[list[str]]:
    text = (AGENTS / "00_总体设计.md").read_text(encoding="utf-8")
    rows, in_table = [], False
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.startswith("|") else None
        if cells and cells[:4] == ["#", "Agent", "代号", "所在区"]:
            in_table = True
            continue
        if not in_table:
            continue
        if cells is None:
            break
        if set("".join(cells)) <= set("-: "):
            continue
        rows.append(cells)
    return rows


def test_overview_roster_matches_nine() -> None:
    rows = _roster_rows()
    assert len(rows) == len(roster.NINE) == 9, f"00_总体设计 名册 {len(rows)} 行"
    for cells, (code, name, side) in zip(rows, roster.NINE, strict=True):
        assert cells[1] == name and cells[2] == f"`{code}`" and cells[3] == ZONE[side], cells
        assert (AGENTS / "roles" / f"{code}.md").exists()
    text = (AGENTS / "00_总体设计.md").read_text(encoding="utf-8")
    assert "调研助手不是 Agent" in text
    for name, code in roster.TOOL_LAYER.items():
        assert code in text, f"名册须写明 {name} 已降为工具层 {code}"
