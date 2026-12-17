"""六期 C34：总成 v3.2 附录 B“只需回刷的文档”四条与 IRE 模板包去人日（issue #1535）。

已拍板的事（12-14 工序 v2 第十二节第 2 问、59 稿 5 态、T26 并入 T21）不再在现行文档里写成“待定”或旧说法。
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

STALE = [
    ("docs/工序作业设计-v2.md", "专家认可后回写产品基线"),
    ("docs/知识中心规划定稿.md", "**待定**"),
    ("docs/知识中心规划定稿.md", "6.1，待负责人确认"),
    ("docs/术语表.md", "随第 3 批（58 号稿工序定稿）定稿后补入"),
    ("docs/术语表.md", "| T26 |"),
    ("docs/全面优化方案.md", "58 三态断言"),
]


@pytest.mark.parametrize(("rel", "old"), STALE)
def test_stale_sentence_removed(rel: str, old: str) -> None:
    assert old not in (ROOT / rel).read_text(encoding="utf-8"), f"{rel} 仍有旧句：{old}"


def test_baseline_writeback_owner_is_km_and_business_lead() -> None:
    for rel in ("docs/工序作业设计-v2.md", "docs/知识中心规划定稿.md"):
        assert "知识管理员审、业务负责人批" in (ROOT / rel).read_text(encoding="utf-8"), rel


def test_t21_carries_gate_terms() -> None:
    row = next(line for line in (ROOT / "docs/术语表.md").read_text(encoding="utf-8").splitlines() if line.startswith("| T21 |"))
    for word in ("关口 0", "关口 ①", "关口 ②", "关口 ③", "项目全景"):
        assert word in row, word


def test_ire_template_has_no_person_days() -> None:
    hits = [p.name for p in (ROOT / "design/templates/IRE").glob("*.md") if "人日" in p.read_text(encoding="utf-8")]
    assert not hits, hits
