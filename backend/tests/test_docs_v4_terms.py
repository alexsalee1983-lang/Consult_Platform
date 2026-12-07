"""六期 A176：现行设计文档不再出现 v4 禁用的知识健康旧词（负责人 2026-12-08“全部按建议”）。

决策记录、工作项编号、一期开发计划是历史记录，原样保留，不在检查范围内。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parents[2] / "docs"
BANNED = re.compile(r"近期可写率|⛔|够写|有短板|把握不大|够不够")
CURRENT_DOCS = [
    "知识健康口径v3.3.md",
    "知识中心整体架构.md",
    "知识中心开发计划v3.3.md",
    "平台整体设计总成.md",
    "模块约定.md",
    "交付链人机分工与页面.md",
    "4A架构设计.md",
]


@pytest.mark.parametrize("name", CURRENT_DOCS)
def test_current_docs_use_v4_terms(name: str) -> None:
    text = (DOCS / name).read_text(encoding="utf-8")
    hits = [f"{i}: {m.group(0)}" for i, line in enumerate(text.splitlines(), 1) for m in BANNED.finditer(line)]
    assert not hits, f"{name} 仍有 v4 禁用旧词：{hits[:10]}"
