"""六期 C27（#1436）：docs/术语表.md 是唯一词表，必须能被 A194 禁词扫描直接机读。

机读约定（与术语表第一节一致）：词条表每行 `| 编号 | 类别 | 标准用词 | 禁用旧词 | 范围 | 说明 |`；
多个词用“、”分隔；“—”表示无；范围只取 界面 / 全仓。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GLOSSARY = ROOT / "docs" / "术语表.md"
HEADER = ["编号", "类别", "标准用词", "禁用旧词", "范围", "说明"]
SCOPES = {"界面", "全仓"}


def _split(cell: str) -> list[str]:
    cell = cell.strip()
    return [] if cell in ("", "—") else [w.strip() for w in cell.split("、") if w.strip()]


def load_glossary(path: Path = GLOSSARY) -> list[dict[str, object]]:
    """解析术语表词条表；A194 扫描与本测试共用这一种读法。"""
    rows: list[dict[str, object]] = []
    in_table = False
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.startswith("|") else None
        if cells == HEADER:
            in_table = True
            continue
        if not in_table:
            continue
        if cells is None:
            in_table = False
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        assert len(cells) == len(HEADER), f"列数不对：{line}"
        rows.append({
            "id": cells[0], "category": cells[1], "terms": _split(cells[2]),
            "banned": _split(cells[3]), "scope": cells[4], "note": cells[5],
        })
    return rows


def test_glossary_parses() -> None:
    rows = load_glossary()
    assert len(rows) >= 15
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids)), "编号重复"
    for r in rows:
        assert re.fullmatch(r"T\d{2}", str(r["id"])), r
        assert r["scope"] in SCOPES, r


def test_decided_terms_present() -> None:
    """第五节 #1～#3 已定的用词，和平台名、角色简称。"""
    terms = {t for r in load_glossary() for t in r["terms"]}  # type: ignore[union-attr]
    for t in ["标准保护", "严格保护", "标准", "深度", "推理模型", "标准模型", "轻量模型",
              "审批", "审核", "认可", "待签署", "安全咨询 Agent 平台",
              "顾问", "项目经理", "知识专家", "知识管理员", "业务负责人", "系统管理员", "安全审计员", "可写率"]:
        assert t in terms, f"术语表缺 {t}"


def test_banned_never_collides_with_standard() -> None:
    rows = load_glossary()
    terms = {t for r in rows for t in r["terms"]}  # type: ignore[union-attr]
    for r in rows:
        for b in r["banned"]:  # type: ignore[union-attr]
            assert b not in terms, f"{r['id']} 禁用词 {b} 同时是标准用词"
    for b in ["标准档", "严格档", "深度档", "轻量档", "咨询业务负责人", "安全咨询平台", "就绪度"]:
        assert any(b in r["banned"] for r in rows), f"禁用词缺 {b}"  # type: ignore[operator]


def test_process_terms_settled() -> None:
    """工序/节点/关口用词按工序 v2 定稿（C34：T26 并入 T21，只留一行）。"""
    rows = [r for r in load_glossary() if str(r["category"]).startswith("工序/节点/关口")]
    assert len(rows) == 1 and "关口 0" in rows[0]["terms"] and "第 3 批" not in str(rows[0]["note"])
