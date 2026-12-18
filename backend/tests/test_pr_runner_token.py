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


def test_run_plan_keeps_failure_when_later_env_issue(tmp_path: Path, monkeypatch) -> None:
    """先真失败、后环境问题：结论保持“不通过”，不被“环境问题未测”覆盖。"""
    classes = iter([("真失败", "boom"), ("环境问题", "")])
    monkeypatch.setattr(R, "run_step", lambda st, cwd: (1, "x"))
    monkeypatch.setattr(R, "triage", lambda st, rc, out, rerun: next(classes))
    steps = R.parse_test_plan("```test-plan\nexit 2 => exit 0\nexit 1 => exit 0\n```")
    assert steps and len(steps) == 2
    verdict, rows = R.run_plan(steps, str(tmp_path), tmp_path)
    assert verdict == "不通过" and "| P2 |" in rows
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


# ---- DeepSeek / OpenAI 兼容 usage（2026-12-16 适配）----
DS = {"prompt_tokens": 1000, "completion_tokens": 50, "prompt_cache_hit_tokens": 800, "prompt_cache_miss_tokens": 200}


def test_norm_usage_deepseek_and_claude() -> None:
    assert R.norm_usage(DS) == (1000, 50, 800, 200)
    assert R.norm_usage({"prompt_tokens": 100, "completion_tokens": 5}) == (100, 5, 0, 100)
    assert R.norm_usage({"input_tokens": 10, "cache_read_input_tokens": 90, "cache_creation_input_tokens": 5,
                         "output_tokens": 3}) == (105, 3, 90, 15)
    assert R.norm_usage({"prompt_tokens": None, "input_tokens": None}) is None
    assert R.norm_usage("x") is None


def test_context_of_deepseek_and_none_safe() -> None:
    assert R.context_of(json.dumps({"usage": DS})) == 1000
    assert R.context_of('{"usage":{"input_tokens":null,"cache_read_input_tokens":7}}') == 7


def test_usage_detail_sums_per_call_without_double_counting(tmp_path: Path) -> None:
    f = tmp_path / "a.jsonl"
    f.write_text("\n".join(json.dumps(o) for o in [
        {"id": "c1", "usage": DS}, {"id": "c1", "usage": DS}, {"id": "c2", "usage": DS}]) + "\n", encoding="utf-8")
    assert R.usage_detail(f) == (2000, 100, 1600, 400)  # c1 重复行只算一次
    assert R.session_usage(f) == 2100


def test_usage_detail_prefers_final_summary_over_per_call(tmp_path: Path) -> None:
    f = tmp_path / "b.jsonl"
    f.write_text(json.dumps({"usage": DS}) + "\n{\n  \"meta\": {\"usage\": "
                 + json.dumps({"prompt_tokens": 5000, "completion_tokens": 100, "prompt_cache_hit_tokens": 4000,
                               "prompt_cache_miss_tokens": 1000}) + "}\n}\n", encoding="utf-8")
    assert R.usage_detail(f) == (5000, 100, 4000, 1000)  # 取汇总，不叠加逐次


def test_usage_csv_hit_rate(tmp_path: Path) -> None:
    f = tmp_path / "u.csv"
    R.record_usage(1, "A", "不通过", True, 10, 1000, 50, 60, path=f, hit=800, miss=200)
    R.record_usage(2, "A", "通过", False, 0, 0, 0, 5, path=f)
    assert "缓存命中token" in f.read_text(encoding="utf-8").splitlines()[0]
    assert "命中率 80%" in R.usage_summary(path=f)


def _fake_agent(tmp_path: Path, lines: list[str]) -> list[str]:
    script = tmp_path / "agent.py"
    script.write_text("import sys\nfor l in sys.argv[1:]:\n    print(l, flush=True)\n", encoding="utf-8")
    return [sys.executable, str(script), *lines]


def test_run_agent_caps_on_deepseek_calls(tmp_path: Path) -> None:
    lines = [json.dumps({"usage": DS})] * 5
    st = R.run_agent(_fake_agent(tmp_path, lines), str(tmp_path), {}, tmp_path / "o.jsonl", 30000, max_calls=3)
    assert st["calls"] == 3 and st["call_capped"]
    big = [json.dumps({"usage": {"prompt_tokens": 99999, "completion_tokens": 1}})]
    st = R.run_agent(_fake_agent(tmp_path, big), str(tmp_path), {}, tmp_path / "o2.jsonl", 30000)
    assert st["capped"]


def test_run_agent_caps_by_calls_when_no_usage(tmp_path: Path) -> None:
    lines = [json.dumps({"type": "assistant", "message": {"content": [{"type": "text"}]}})] * 6
    st = R.run_agent(_fake_agent(tmp_path, lines), str(tmp_path), {}, tmp_path / "o.jsonl", 30000, max_calls=4)
    assert st["calls"] == 4 and st["call_capped"] and st["ctx_calls"] == 0


def test_stats_line_flags_missing_usage() -> None:
    base = {"sessions": 1, "calls": 3, "avg_ctx": 0, "max_ctx": 0, "tokens": 0, "ctx_calls": 0, "hit": 0, "miss": 0}
    assert "未读到用量" in R.stats_line(base)
    ok = {**base, "tokens": 1050, "ctx_calls": 3, "hit": 800, "miss": 200}
    line = R.stats_line(ok)
    assert "未读到" not in line and "命中率 80%" in line


def test_prompt_fixed_prefix_byte_identical() -> None:
    def fmt(pr: int) -> str:
        return R.PROMPT.format(pr=pr, env="B", dir=f"/d{pr}", web="8280", head=f"{pr:07d}", logdir=f"/l/{pr}",
                               verdict="不通过", why=f"原因{pr}", up="已 down", howto=f"h{pr}", recheck="",
                               failed=f"f{pr}", gh="gh", ctx_max=30000, tool_max=4000, max_calls=60)

    a, b = fmt(1), fmt(2)
    fixed = R.PROMPT_FIXED.format(gh="gh", ctx_max=30000, tool_max=4000, max_calls=60)
    assert a.encode().startswith(fixed.encode()) and b.encode().startswith(fixed.encode())
    assert a[:len(fixed)] == b[:len(fixed)]
    assert a[len(fixed):] != b[len(fixed):]
    for k in ("{pr}", "{head}", "{logdir}", "{dir}", "{env}", "{why}", "{failed}"):
        assert k not in R.PROMPT_FIXED  # 固定前缀不含每单变量


def test_build_prompt_prefix_stable_across_prs(tmp_path: Path) -> None:
    p1 = R.build_prompt("A", 11, "aaaaaaa1", tmp_path, "不通过", "x", "0", "## 怎么测\nfoo", [])
    p2 = R.build_prompt("B", 22, "bbbbbbb2", tmp_path, "通过", "y", "1", "## 怎么测\nbar", [])
    fixed = R.PROMPT_FIXED.format(gh=R.GH, ctx_max=R.CTX_MAX, tool_max=R.TOOL_OUTPUT_MAX, max_calls=R.MAX_CALLS or "不限")
    assert p1.startswith(fixed) and p2.startswith(fixed)


def _rows(f: Path, rows: list[tuple]) -> None:
    import csv
    with f.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(R.USAGE_FIELDS)
        for r in rows:
            w.writerow(r)


def test_usage_baseline_last_n_days(tmp_path: Path) -> None:
    """A254：测试助手导出 7 天账单作基线——近 N 天合计、0 token 直跑占比、每单均值与单单峰值、额度用完单数。"""
    f = tmp_path / "u.csv"
    _rows(f, [
        ("2026-12-01 10:00:00", 9, "A", "通过", "是", 50, 900000, 1000, 600, 0, 0),  # 窗口外
        ("2026-12-10 10:00:00", 1, "A", "通过", "否", 0, 0, 0, 60, 0, 0),
        ("2026-12-12 10:00:00", 2, "B", "不通过", "是", 10, 20000, 1000, 300, 15000, 5000),
        ("2026-12-16 10:00:00", 3, "C", "调用额度用完", "是", 60, 40000, 3000, 900, 0, 0),
        ("2026-12-16 11:00:00", 4, "D", "通过", "否", 0, 0, 0, 120, 0, 0),
    ])
    out = R.usage_baseline(path=f, days=7, today="2026-12-16")
    assert "2026-12-10～2026-12-16" in out
    assert "4 单" in out and "0 token 直跑 2 单（50%）" in out
    assert "起会话 2 单" in out and "调用额度用完 1 单" in out
    assert "调用 70 次" in out and "输入 60000 / 输出 4000" in out
    assert "每会话单均 调用 35 次、token 32000" in out  # (60000+4000)/2
    assert "单单峰值 调用 60 次、token 43000（PR #3）" in out
    assert "命中率 75%" in out
    assert R.usage_baseline(path=f, days=7, today="2027-02-01").startswith("无记账数据")
    assert R.usage_baseline(path=tmp_path / "none.csv") == "无记账数据"


def test_usage_baseline_cli(tmp_path: Path, monkeypatch, capsys) -> None:
    f = tmp_path / "u.csv"
    R.record_usage(1, "A", "通过", False, 0, 0, 0, 30, path=f)
    monkeypatch.setattr(R, "USAGE_CSV", f)
    monkeypatch.setattr(sys, "argv", ["pr_test_runner.py", "--usage-baseline", "7"])
    assert R.main() == 0
    assert "近 7 天" in capsys.readouterr().out
