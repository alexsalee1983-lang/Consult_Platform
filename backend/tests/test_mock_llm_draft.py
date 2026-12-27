"""issue 1962：模拟模型起草（_chain，N7 #2273 合并后）只回填本项目证据里的编号，不照抄提示词示例（[I-01] [D-02] [O-01]）。"""
import importlib.util
from pathlib import Path

from app.project.runs import OUTPUT_RULES
from app.services import injection

_SPEC = importlib.util.spec_from_file_location(
    "mock_llm_app", Path(__file__).resolve().parents[2] / "tools" / "mock_llm" / "app.py")
assert _SPEC and _SPEC.loader
mock = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mock)


def test_draft_uses_only_codes_inside_data_block() -> None:
    q = f"任务：交付链第 3 步。\n{OUTPUT_RULES}\n# 本项目证据\n\n" + injection.as_data("本项目证据", "[O-01] 现场观察：夜班一人值守")
    out = mock._chain(q)
    assert "[O-01]" in out
    assert "D-02" not in out and "I-01" not in out


def test_draft_without_data_block_falls_back_to_whole_question() -> None:
    assert "[S-02]" in mock._chain("交付链第 3 步 证据 S-02")


def test_draft_with_empty_codes_in_data_block_marks_inference() -> None:
    q = "交付链第 4 步 示例 [D-02]\n" + injection.as_data("D3", "无编号")
    out = mock._chain(q)
    assert "D-02" not in out and "[推断]" in out
