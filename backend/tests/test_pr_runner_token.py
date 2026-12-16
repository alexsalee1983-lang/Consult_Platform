"""测试机 PR 调度脚本的 Token 硬约束：机读测试计划解析、失败分诊、记账与按天汇总、调用与 token 上限（2026-12-16）。"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "pr_test_runner.py"
spec = importlib.util.spec_from_file_location("pr_test_runner", SCRIPT)
assert spec and spec.loader
R = importlib.util.module_from_spec(spec)
sys.modules["pr_test_runner"] = R
spec.loader.exec_module(R)

BODY = """## 怎么测
```test-plan
# 注释
echo ok => exit 0
echo hello => contains hell
echo hello => not-contains zzz
false => exit 1
```
"""


def test_plan_parse_ok() -> None:
    steps = R.parse_test_plan(BODY)
    assert steps is not None and len(steps) == 4
    assert steps[0] == {"cmd": "echo ok", "kind": "exit", "val": 0}
    assert steps[1]["kind"] == "contains" and steps[2]["kind"] == "not-contains"


def test_plan_parse_rejects_bad() -> None:
    assert R.parse_test_plan("没有块") is None
    assert R.parse_test_plan("```test-plan\n```") is None
    assert R.parse_test_plan("```test-plan\necho x\n```") is None  # 缺期望
    assert R.parse_test_plan("```test-plan\necho x => 看着办\n```") is None
    assert R.parse_test_plan("```test-plan\necho x => exit 0\n手工看页面\n```") is None  # 任一行不合格整体退回会话


def test_triage_classes(monkeypatch) -> None:
    st = {"cmd": "x", "kind": "exit", "val": 0}
    assert R.triage(st, 0, "ok", lambda: (0, ""))[0] == "通过"
    assert R.triage(st, 1, "Cannot connect to the Docker daemon", lambda: (0, ""))[0] == "环境问题"
    assert R.triage(st, 124, "", lambda: (0, ""))[0] == "环境问题"  # 超时
    assert R.triage(st, 1, "boom", lambda: (0, "ok"))[0] == "偶发"
    cls, tail = R.triage(st, 1, "boom", lambda: (1, "\n".join(f"l{i}" for i in range(80))))
    assert cls == "真失败" and len(tail.splitlines()) == 50 and tail.endswith("l79")
    monkeypatch.setattr(R, "FLAKY_RETRY", 0)
    assert R.triage(st, 1, "boom", lambda: (0, "ok"))[0] == "真失败"  # 关闭重跑


def test_run_plan_real_commands(tmp_path: Path) -> None:
    steps = R.parse_test_plan("```test-plan\necho hi => contains hi\nexit 3 => exit 3\n```")
    assert steps
    verdict, rows = R.run_plan(steps, str(tmp_path), tmp_path)
    assert verdict == "通过" and "P2" in rows
    bad = R.parse_test_plan("```test-plan\nexit 2 => exit 0\n```")
    assert bad
    verdict, _ = R.run_plan(bad, str(tmp_path), tmp_path)
    assert verdict == "不通过"
    assert (tmp_path / "failed.txt").exists()


def test_usage_csv_and_summary(tmp_path: Path) -> None:
    f = tmp_path / "sub" / "usage.csv"
    R.record_usage(1, "A", "通过", False, 0, 0, 0, 60, path=f)
    R.record_usage(2, "B", "不通过", True, 12, 1000, 200, 600, path=f)
    lines = f.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(R.USAGE_FIELDS) and len(lines) == 3
    out = R.usage_summary(path=f)
    assert "2 单" in out and "起会话 1 单" in out and "调用 12 次" in out and "输入 1000 / 输出 200" in out
    assert R.usage_summary(path=f, day="1999-01-01") == "无记账数据"
    assert R.usage_summary(path=tmp_path / "none.csv") == "无记账数据"


def test_usage_split(tmp_path: Path) -> None:
    f = tmp_path / "a.jsonl"
    f.write_text(json.dumps({"type": "result", "usage": {"input_tokens": 5, "cache_read_input_tokens": 100,
                                                          "output_tokens": 7}}) + "\n", encoding="utf-8")
    assert R.usage_split(f) == (105, 7)
    assert R.usage_split(tmp_path / "missing") == (0, 0)


def test_limits_have_defaults() -> None:
    assert R.MAX_CALLS > 0 and R.TOKEN_BUDGET > 0 and R.CTX_MAX > 0 and R.MAX_SESSIONS > 0
