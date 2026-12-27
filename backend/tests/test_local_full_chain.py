"""N8（issue 2274）本机一键全链预演脚本 scripts/local_full_chain.py 的守护测试。

只测纯逻辑：.env 前置检查一次列全部缺项、--init 生成的测试账号、全链结果汇总（先列全部缺口再判失败）、
起跑命令带对模拟模型 profile 和造数命令。不起 Docker、不开浏览器。
"""

from __future__ import annotations

import base64
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "local_full_chain.py"


def _load():
    spec = importlib.util.spec_from_file_location("local_full_chain", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GOOD = {
    "APP_ENV": "dev",
    "LLM_BASE_URL": "http://mock-llm:8000/v1",
    "LLM_EXTERNAL": "false",
    "TEST_LEAD_USERNAME": "lead_a",
    "TEST_LEAD_PASSWORD": "x" * 16,
    "TEST_LEAD_TOTP_SECRET": "JBSWY3DP" + "EHPK3PXP",
    "TEST_LEAD2_USERNAME": "lead_b",
    "TEST_LEAD2_PASSWORD": "y" * 16,
    "TEST_LEAD2_TOTP_SECRET": "KRSXG5CT" + "MVRXEZLU",  # 运行时拼接，免 gitleaks 误报
}


def test_parse_env_skips_comments_and_quotes(tmp_path: Path) -> None:
    m = _load()
    p = tmp_path / ".env"
    p.write_text("# 注释\nAPP_ENV=dev\n\nLLM_BASE_URL=\"http://mock-llm:8000/v1\"\nEMPTY=\n", encoding="utf-8")
    assert m.parse_env(p) == {"APP_ENV": "dev", "LLM_BASE_URL": "http://mock-llm:8000/v1", "EMPTY": ""}


def test_preflight_ok() -> None:
    assert _load().preflight(GOOD) == []


def test_preflight_lists_every_missing_item_at_once() -> None:
    m = _load()
    env = {"APP_ENV": "prod", "LLM_BASE_URL": "", "LLM_EXTERNAL": "true", "TEST_LEAD_USERNAME": "a"}
    reasons = m.preflight(env)
    text = "\n".join(reasons)
    assert len(reasons) >= 5   # 环境、模型地址、外部模型、两位业务负责人各缺项：一次列全，不一项一项报
    assert "APP_ENV" in text and "LLM_BASE_URL" in text and "LLM_EXTERNAL" in text
    assert "TEST_LEAD_PASSWORD" in text and "TEST_LEAD2_USERNAME" in text


def test_preflight_rejects_same_lead_twice() -> None:
    env = dict(GOOD, TEST_LEAD2_USERNAME="lead_a")
    assert any("同一个" in r for r in _load().preflight(env))


def test_init_lines_fill_only_missing() -> None:
    m = _load()
    env = {"APP_ENV": "dev", "TEST_LEAD_USERNAME": "lead_a", "TEST_LEAD_PASSWORD": "p" * 16, "TEST_LEAD_TOTP_SECRET": "JBSWY3DPEHPK3PXP"}
    lines = m.init_lines(env)
    keys = [ln.split("=", 1)[0] for ln in lines if ln and not ln.startswith("#")]
    assert "TEST_LEAD_USERNAME" not in keys   # 已有的不覆盖
    assert {"LLM_BASE_URL", "TEST_LEAD2_USERNAME", "TEST_LEAD2_PASSWORD", "TEST_LEAD2_TOTP_SECRET"} <= set(keys)
    got = dict(ln.split("=", 1) for ln in lines if ln and not ln.startswith("#"))
    base64.b32decode(got["TEST_LEAD2_TOTP_SECRET"])   # 合法 Base32
    assert len(got["TEST_LEAD2_PASSWORD"]) >= 16
    assert m.preflight({**env, **got}) == []


def test_init_lines_never_touch_prod() -> None:
    m = _load()
    assert m.init_lines({"APP_ENV": "prod"}) == []


def test_summarize_lists_all_gaps_then_fails(tmp_path: Path) -> None:
    m = _load()
    out = tmp_path / "soc-full-chain.json"
    out.write_text(json.dumps({"project": "BANK-ABC123", "rows": [{"step": "立项", "ok": True}, {"step": "启动会", "ok": True}],
                               "gaps": [{"step": "D3 签署", "route": "/project/BANK-ABC123/d3", "reason": "门禁：还没有完成的质量评审"},
                                        {"step": "处置终确认", "reason": "按钮灰着", "known": True}]}), encoding="utf-8")
    ok, text = m.summarize(out, exit_code=1, log=tmp_path / "pw.log")
    assert ok is False
    assert "BANK-ABC123" in text and "动作通过 2" in text and "缺口 2" in text
    assert "D3 签署｜/project/BANK-ABC123/d3｜门禁：还没有完成的质量评审" in text
    assert "处置终确认" in text and "已登记" in text


def test_summarize_zero_gaps_passes(tmp_path: Path) -> None:
    m = _load()
    out = tmp_path / "soc-full-chain.json"
    out.write_text(json.dumps({"project": "BANK-ZZZ999", "rows": [{"step": "立项", "ok": True}], "gaps": []}), encoding="utf-8")
    ok, text = m.summarize(out, exit_code=0, log=tmp_path / "pw.log")
    assert ok is True and "缺口 0" in text and "通过" in text


def test_summarize_no_result_file_is_failure(tmp_path: Path) -> None:
    m = _load()
    ok, text = m.summarize(tmp_path / "none.json", exit_code=1, log=tmp_path / "pw.log")
    assert ok is False and "没有结果文件" in text


def test_summarize_zero_gaps_but_playwright_failed(tmp_path: Path) -> None:
    m = _load()   # 页面打开是硬断言：没记缺口但 Playwright 退出非 0 也算不通过
    out = tmp_path / "soc-full-chain.json"
    out.write_text(json.dumps({"project": "BANK-ZZZ999", "rows": [], "gaps": []}), encoding="utf-8")
    ok, _ = m.summarize(out, exit_code=1, log=tmp_path / "pw.log")
    assert ok is False


def test_commands_use_mock_profile_and_seed() -> None:
    m = _load()
    cmds = m.plan_commands(project="cp-local", build=True)
    up = " ".join(cmds["up"])
    assert "--profile mock-llm" in up and "--wait" in up and "--build" in up and "-p cp-local" in up
    assert "--build" not in " ".join(m.plan_commands(project="cp-local", build=False)["up"])
    imp = " ".join(cmds["survey"])
    assert "survey-import" in imp and "knowledge/question_bank/" in imp
    assert "e2e-seed" in cmds["seed_cmd"] and "-p cp-local" in cmds["seed_cmd"]
    assert cmds["playwright"][-2:] == ["e2e/soc-full-chain.spec.js", "--workers=1"]
