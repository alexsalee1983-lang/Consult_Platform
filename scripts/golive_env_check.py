#!/usr/bin/env python3
"""上线当天配置清单只读检查（六期 #2606，#1228 X5；部署手册第七节“上线当天配置清单”）。

只读 .env（或 --env-file 指定）与环境变量（环境变量优先），逐项比对期望值，
只输出“项 / 期望 / 实际 / ok|no”；密钥类只显示“已设/未设”，不打印值。退出码 = no 的项数。
用法：python scripts/golive_env_check.py [--env-file .env]
未设置的项按 config.py 默认值判（KB_CANDIDATE_DAYS 默认 7、REGRESSION_GATE 默认 false，都判 no）。
"""
from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

TRUE = {"1", "true", "yes", "on"}
SECRET_KEYS = {"TEST_ACCOUNT_USERNAME", "TEST_ACCOUNT_PASSWORD", "TEST_ACCOUNT_TOTP_SECRET",
               "BOOTSTRAP_ADMIN_USERNAME", "BOOTSTRAP_ADMIN_PASSWORD", "BOOTSTRAP_ADMIN_TOTP_SECRET"}

# (变量, 期望描述, 默认值, 判定函数)
CHECKS: list[tuple[str, str, str, Callable[[str], bool]]] = [
    ("APP_ENV", "prod", "dev", lambda v: v == "prod"),
    ("KB_CANDIDATE_DAYS", "0", "7", lambda v: v.isdigit() and int(v) == 0),
    ("REGRESSION_GATE", "true", "false", lambda v: v.lower() in TRUE),
    ("REGRESSION_GATE_AS", "非空", "", lambda v: bool(v)),
    ("COOKIE_SECURE", "true", "true", lambda v: v.lower() in TRUE),
    ("LLM_EXTERNAL", "false", "false", lambda v: v.lower() not in TRUE),
    ("JOB_BULK_WORKERS", "≠0", "3", lambda v: v.isdigit() and int(v) > 0),
    ("KB_EVAL_GATE", "true", "true", lambda v: v.lower() in TRUE),
    ("KB_INGEST_DIR", "非空", "", lambda v: bool(v)),
    ("KB_INGEST_USER", "非空", "", lambda v: bool(v)),
]
# 生产不得配置的测试/引导账号（只判有没有，不打印值）
FORBIDDEN = sorted(SECRET_KEYS)


def read_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for ln in path.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, _, v = ln.partition("=")
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def run_checks(env: Mapping[str, str]) -> list[tuple[str, str, str, bool]]:
    rows: list[tuple[str, str, str, bool]] = []
    for key, expect, default, ok_fn in CHECKS:
        val = env.get(key, default).strip()
        shown = val if val != "" else "(未设)"
        rows.append((key, expect, shown, ok_fn(val)))
    for key in FORBIDDEN:
        has = bool(env.get(key, "").strip())
        rows.append((key, "未设", "已设" if has else "未设", not has))
    # 占位：依据层影子期，待 #2496 合并后补变量名
    rows.append(("依据层影子期(待#2496)", "待补变量名", "-", True))
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", default=".env")
    args = ap.parse_args(argv)
    env = read_env_file(Path(args.env_file))
    env.update({k: v for k, v in os.environ.items() if k in env or k in {c[0] for c in CHECKS} | SECRET_KEYS})
    rows = run_checks(env)
    print(f"{'项':<28}{'期望':<12}{'实际':<12}结果")
    for key, expect, shown, ok in rows:
        print(f"{key:<28}{expect:<12}{shown if key not in SECRET_KEYS else shown:<12}{'ok' if ok else 'no'}")
    return sum(1 for r in rows if not r[3])


if __name__ == "__main__":
    sys.exit(main())
