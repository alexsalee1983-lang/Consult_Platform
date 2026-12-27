#!/usr/bin/env python3
"""N8（issue 2274）本机一键全链预演：开发线推送前在本机跑一遍 SOC 全链，把结果贴进 PR，测试机轮数 ≤2。

    python scripts/local_full_chain.py --init     # 首次：.env 里缺的模拟模型地址、两位业务负责人种子账号自动补上（只补缺项）
    python scripts/local_full_chain.py            # 起整套（含模拟模型）→ 导入调研题库 → 跑 e2e/soc-full-chain.spec.js → 汇总
    python scripts/local_full_chain.py --seg 4    # 只跑段 4：spec 用 e2e-seed 现造到前一关口
    python scripts/local_full_chain.py --no-up    # 整套已在跑时跳过 compose

一条命令包含：种子账号（#1855，TEST_LEAD_* / TEST_LEAD2_*，后端启动时按 .env 建好）+ 调研题库（survey-import）
+ 双项目经理（spec 立项后把第二位业务负责人加为项目经理）+ 模拟模型（compose --profile mock-llm）。
判定：前置缺项一次列全再退出；spec 内页内动作走不通记缺口继续走，跑完先列全部缺口（含门禁 reasons）再判失败。
只用虚拟客户（BANK-xxxxxx 新代号）与模拟模型，不接真实模型、不联网；大输出落 frontend/e2e/out/，终端只出汇总。
只用标准库；Docker、Node（npm install 过的 frontend）是本机前置。退出码：0 全链 0 缺口，1 有缺口或失败，2 前置不满足。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend"
OUT_DIR = FRONT / "e2e" / "out"
RESULT = OUT_DIR / "soc-full-chain.json"
SPEC = "e2e/soc-full-chain.spec.js"
MOCK_URL = "http://mock-llm:8000/v1"
LEADS = ("TEST_LEAD", "TEST_LEAD2")
FIELDS = ("USERNAME", "PASSWORD", "TOTP_SECRET")


def parse_env(path: Path) -> dict[str, str]:
    """读 .env：跳过注释和空行，去掉值两侧引号。"""
    env: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def preflight(env: dict[str, str]) -> list[str]:
    """.env 前置检查：一次列出全部缺项（不报一项退一次）。"""
    reasons: list[str] = []
    if env.get("APP_ENV", "dev") not in ("dev", "test"):
        reasons.append(f"APP_ENV={env.get('APP_ENV')}：种子账号与 e2e-seed 只在 dev / test 生效，预演只能在开发测试环境跑")
    if env.get("LLM_BASE_URL", "") != MOCK_URL:
        reasons.append(f"LLM_BASE_URL 须为 {MOCK_URL}（模拟模型），现为“{env.get('LLM_BASE_URL', '')}”；--init 可补")
    if env.get("LLM_EXTERNAL", "false").lower() == "true":
        reasons.append("LLM_EXTERNAL=true：预演只用模拟模型，请设为 false")
    for p in LEADS:
        for f in FIELDS:
            if not env.get(f"{p}_{f}"):
                reasons.append(f"缺 {p}_{f}（{'第二位' if p == 'TEST_LEAD2' else ''}业务负责人种子账号）；--init 可补")
    a, b = env.get("TEST_LEAD_USERNAME"), env.get("TEST_LEAD2_USERNAME")
    if a and a == b:
        reasons.append("TEST_LEAD 与 TEST_LEAD2 是同一个账号：处置终确认须由发起人以外的业务负责人确认")
    return reasons


def init_lines(env: dict[str, str]) -> list[str]:
    """--init 要追加到 .env 的行：只补缺项，不覆盖已有值；生产环境一行都不写。"""
    if env.get("APP_ENV", "dev") not in ("dev", "test"):
        return []
    add: list[str] = []
    if not env.get("LLM_BASE_URL"):
        add.append(f"LLM_BASE_URL={MOCK_URL}")
    for i, p in enumerate(LEADS, 1):
        gen = {"USERNAME": f"e2e_lead{i}_{secrets.token_hex(2)}",
               "PASSWORD": secrets.token_urlsafe(18),
               "TOTP_SECRET": base64.b32encode(secrets.token_bytes(20)).decode()}
        add += [f"{p}_{f}={gen[f]}" for f in FIELDS if not env.get(f"{p}_{f}")]
    return ["", "# 本机全链预演（scripts/local_full_chain.py --init 生成，只在 dev/test）", *add] if add else []


def plan_commands(project: str, build: bool) -> dict:
    dc = ["docker", "compose", "-p", project]
    return {
        "up": [*dc, "--profile", "mock-llm", "up", "-d", *(["--build"] if build else []), "--wait"],
        "survey": [*dc, "exec", "-T", "backend", "sh", "-c",
                   "python -m app.cli survey-import knowledge/question_bank/*.yaml"],
        "seed_cmd": f"docker compose -p {project} exec -T backend python -m app.cli e2e-seed",
        "playwright": ["npx", "playwright", "test", SPEC, "--workers=1"],
    }


def summarize(result: Path, exit_code: int, log: Path) -> tuple[bool, str]:
    """全链结果汇总（可直接贴进 PR“本机全链结果”）：先列全部缺口，再给结论。"""
    head = f"本机全链预演 {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%MZ')}"
    if not result.exists():
        return False, f"{head}：未通过，没有结果文件（spec 在写结果前中断，多为前置硬断言；看 {log} 末尾）"
    data = json.loads(result.read_text(encoding="utf-8"))
    rows, gaps = data.get("rows", []), data.get("gaps", [])
    passed = sum(1 for r in rows if r.get("ok"))
    ok = exit_code == 0 and not gaps
    lines = [f"{head}：项目 {data.get('project', '?')}，动作通过 {passed}，缺口 {len(gaps)}，"
             f"Playwright 退出码 {exit_code} → {'通过' if ok else '未通过'}"]
    for g in gaps:
        tag = "（已登记）" if g.get("known") else ""
        lines.append(f"  · {g.get('step', '')}｜{g.get('route', '')}｜{g.get('reason', '')}{tag}")
    if not ok and not gaps:
        lines.append(f"  · 没记缺口但 Playwright 失败（页面打开类硬断言）：看 {log} 末尾")
    return ok, "\n".join(lines)


def _run(cmd: list[str], log: Path, cwd: Path, env: dict[str, str] | None = None) -> int:
    exe = shutil.which(cmd[0]) or cmd[0]   # Windows 上 npx 是 npx.cmd
    with log.open("a", encoding="utf-8") as fh:
        fh.write(f"\n$ {' '.join(cmd)}\n")
        fh.flush()
        return subprocess.run([exe, *cmd[1:]], cwd=cwd, env=env, stdout=fh, stderr=subprocess.STDOUT).returncode


def _tail(log: Path, n: int = 15) -> str:
    return "\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="本机一键全链预演（N8，issue 2274）")
    ap.add_argument("--init", action="store_true", help="向 .env 补模拟模型地址与两位业务负责人种子账号（只补缺项）")
    ap.add_argument("--no-up", action="store_true", help="整套已在跑，跳过 compose up")
    ap.add_argument("--no-build", action="store_true", help="compose up 不重建镜像")
    ap.add_argument("--project", default=os.environ.get("COMPOSE_PROJECT_NAME", "cp-local"), help="compose 项目名")
    ap.add_argument("--seg", default="", help="E2E_SEG，如 4 或 3,4；默认全跑")
    ap.add_argument("--code", default="", help="E2E_SOC_CODE：沿用已走到前一关口的虚拟项目")
    a = ap.parse_args(argv)

    env_file = ROOT / ".env"
    if not env_file.exists():
        print("前置不满足：没有 .env（先 cp .env.example .env，再加 --init）")
        return 2
    env = parse_env(env_file)
    if a.init:
        add = init_lines(env)
        if add:
            with env_file.open("a", encoding="utf-8") as fh:
                fh.write("\n".join(add) + "\n")
            print(f"已向 .env 补 {sum(1 for x in add if '=' in x)} 项（值不打印）；种子账号在后端下次启动时建")
            env = parse_env(env_file)
    reasons = preflight(env)
    if not shutil.which("docker"):
        reasons.append("本机没有 docker：预演要在本机起整套（compose）并在后端容器里导题库、造数，先装 Docker Desktop")
    if not (FRONT / "node_modules" / "@playwright" / "test").exists():
        reasons.append("frontend 没装依赖：cd frontend && npm install")
    if reasons:
        print("前置不满足（全部列出）：\n" + "\n".join(f"  · {r}" for r in reasons))
        return 2

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    lock = OUT_DIR / "local-full-chain.lock"
    try:   # 同一时刻只跑一份
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        print(f"已有一份预演在跑（锁 {lock}）；确认没在跑就删掉锁文件再起")
        return 2
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    log = OUT_DIR / f"local-full-chain-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.log"
    try:
        cmds = plan_commands(a.project, build=not a.no_build)
        if not a.no_up and _run(cmds["up"], log, ROOT):
            print(f"环境起不来（compose up 失败），未跑全链；日志 {log}\n{_tail(log)}")
            return 2
        if _run(cmds["survey"], log, ROOT):
            print(f"调研题库导入失败，未跑全链；日志 {log}\n{_tail(log)}")
            return 2
        RESULT.unlink(missing_ok=True)   # 防止读到上一轮的结果
        pw_env = dict(os.environ)
        pw_env.update({k: env[k] for k in env if k.startswith(LEADS)})
        pw_env.setdefault("E2E_BASE_URL", f"http://localhost:{env.get('WEB_PORT', '8080')}")
        pw_env["E2E_SEED_CMD"] = cmds["seed_cmd"]
        if a.seg:
            pw_env["E2E_SEG"] = a.seg
        if a.code:
            pw_env["E2E_SOC_CODE"] = a.code
        code = _run(cmds["playwright"], log, FRONT, env=pw_env)
        ok, text = summarize(RESULT, code, log)
        (OUT_DIR / "local-full-chain.md").write_text(text + "\n", encoding="utf-8")
        print(text)
        print(f"日志 {log}；汇总 {OUT_DIR / 'local-full-chain.md'}（贴进 PR）")
        return 0 if ok else 1
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
