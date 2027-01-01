"""上线当天配置清单检查脚本 scripts/golive_env_check.py（#2606）：假 env 覆盖 ok / no。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_P = Path(__file__).resolve().parents[2] / "scripts" / "golive_env_check.py"
_spec = importlib.util.spec_from_file_location("golive_env_check", _P)
assert _spec and _spec.loader
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

GOOD = {"APP_ENV": "prod", "KB_CANDIDATE_DAYS": "0", "REGRESSION_GATE": "true", "REGRESSION_GATE_AS": "evaluator",
        "COOKIE_SECURE": "true", "LLM_EXTERNAL": "false", "JOB_BULK_WORKERS": "3", "KB_EVAL_GATE": "true",
        "KB_INGEST_DIR": "/srv/in", "KB_INGEST_USER": "kb"}


def _res(env: dict[str, str]) -> dict[str, bool]:
    return {k: ok for k, _e, _s, ok in mod.run_checks(env)}


def test_all_ok() -> None:
    assert all(_res(GOOD).values())


@pytest.mark.parametrize("key,bad", [("KB_CANDIDATE_DAYS", "7"), ("REGRESSION_GATE", "false"),
                                     ("COOKIE_SECURE", "false"), ("LLM_EXTERNAL", "true"),
                                     ("JOB_BULK_WORKERS", "0"), ("APP_ENV", "test")])
def test_bad_values(key: str, bad: str) -> None:
    assert _res({**GOOD, key: bad})[key] is False


def test_defaults_flag_unset_items() -> None:
    r = _res({})
    assert r["KB_CANDIDATE_DAYS"] is False and r["REGRESSION_GATE"] is False
    assert r["COOKIE_SECURE"] is True and r["LLM_EXTERNAL"] is True


def test_no_secret_printed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = tmp_path / "env"
    f.write_text("TEST_ACCOUNT_PASSWORD=hunter2-secret\nKB_CANDIDATE_DAYS=0\n", encoding="utf-8")
    rc = mod.main(["--env-file", str(f)])
    out = capsys.readouterr().out
    assert "hunter2-secret" not in out and "TEST_ACCOUNT_PASSWORD" in out and rc > 0
