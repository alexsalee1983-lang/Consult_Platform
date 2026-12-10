#!/usr/bin/env python3
"""六期 #1119：知识验证队列执行器（测试机环境 B 常驻知识验证环境用）。

读资料仓 `ops/b22/queue/*.yaml|*.yml|*.json` 的待跑项，逐步执行，每步落完成标记（状态在本机
`KBQ_STATE_DIR`，不进仓库），中断后从断点续跑；同一时刻只跑一份（锁文件）。
跑完把计数（不贴原文）用 gh 评论到队列项对应的 issue。

队列项格式（YAML 或 JSON）：

    id: run947                 # 唯一，默认取文件名
    issue: 947                 # 回报贴到哪个 issue
    combo: soc-bank            # 组合标签；只认领 KBQ_COMBOS 里的（* 为全部）
    needs: [run855_std]        # 先完成的队列项（可选）
    steps:
      - name: diag_before
        run: "{B} python {D}/ops/b22/diag947.py"
        report: ['^\\[MLPS\\]', '^\\[供给\\]']     # 回报摘录的行（正则；每行截 200 字）
      - name: std3_yes
        run: "{B} python -m app.cli kb-source-publish ... --yes"
        once: true             # 非幂等：中途被杀不自动重跑，挂起并在 issue 留言等人核对
        check: "..."           # 可选：退出码 0 视为已完成（用于续跑时跳过）
      - name: wait_review
        wait: "{B} python -m app.cli kb-jobs-idle"   # 退出码 0 才继续；否则本项挂起，下一轮再查
        label: 后台 kb.agent_review 跑完
      - name: rate_window
        delay: 3600            # 距上一步结束至少 N 秒（投料限流窗口）
      - name: expert_ok
        manual: 知识专家2 成批认可初审未见问题的 46 条   # 人工步骤不等人：记后补人工清单，继续后续步骤

命令里可用占位：{B} 后端容器执行前缀、{D} 容器内资料目录、{O} 本项输出目录、{expert}、{expert2}。
本机差异只写配置文件（默认 scripts/kb_verify_queue.env，见 .env.example），不改本脚本。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = {
    "KBQ_PLATFORM_DIR": str(ROOT),
    "KBQ_KB_DIR": str(Path.home() / "Consult_Knowledge"),
    "KBQ_QUEUE_SUBDIR": "ops/b22/queue",
    "KBQ_MANUAL_LIST": "ops/b22/后补人工清单.md",
    "KBQ_STATE_DIR": str(Path.home() / "kbq-state"),
    "KBQ_COMPOSE_PROJECT": "cpb-kb",
    "KBQ_CONTAINER_KB": "/srv/knowledge/downloads",
    "KBQ_COMBOS": "*",
    "KBQ_EXPERT": "kbexpert",
    "KBQ_EXPERT2": "kbexpert2",
    "KBQ_GH": "gh",
    "KBQ_GH_REPO": "",
    "KBQ_GIT_PUSH": "0",
    "KBQ_STEP_TIMEOUT": "7200",
}
LINE_MAX = 200
ERR_RE = re.compile(r"\b([A-Z][A-Za-z]*(?:Error|Exception))\b")


# ---------- 配置 ----------
def load_config(path: Path | None = None, env: dict | None = None) -> dict:
    cfg = dict(DEFAULTS)
    path = path or Path(os.environ.get("KBQ_ENV_FILE", str(ROOT / "scripts" / "kb_verify_queue.env")))
    if path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip().strip('"').strip("'")
    for k, v in (os.environ if env is None else env).items():
        if k.startswith("KBQ_"):
            cfg[k] = v
    return cfg


def placeholders(cfg: dict, out_dir: Path) -> dict:
    proj = shlex.quote(cfg["KBQ_COMPOSE_PROJECT"])
    return {
        "B": f"docker compose -p {proj} exec -T backend",
        "D": cfg["KBQ_CONTAINER_KB"],
        "O": str(out_dir),
        "expert": cfg["KBQ_EXPERT"],
        "expert2": cfg["KBQ_EXPERT2"],
    }


def fill(cmd: str, ph: dict) -> str:
    for k, v in ph.items():
        cmd = cmd.replace("{" + k + "}", v)
    return cmd


# ---------- 队列 ----------
def _parse(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        return json.loads(text)
    import yaml  # 平台依赖已有 PyYAML；只在读 YAML 队列项时需要

    return yaml.safe_load(text)


def load_queue(qdir: Path, combos: str) -> list[dict]:
    """读队列目录，校验字段，按文件名排序；只留分给本环境组合的项。"""
    wanted = {c.strip() for c in combos.split(",") if c.strip()}
    items = []
    for p in sorted(qdir.glob("*")):
        if p.suffix not in (".yaml", ".yml", ".json") or not p.is_file():
            continue
        item = _parse(p) or {}
        item.setdefault("id", p.stem)
        item["_file"] = p.name
        steps = item.get("steps")
        if not isinstance(item.get("issue"), int) or not isinstance(steps, list) or not steps:
            raise ValueError(f"{p.name}: 需要整数 issue 和非空 steps")
        names = set()
        for i, st in enumerate(steps):
            st.setdefault("name", f"s{i + 1}")
            kinds = [k for k in ("run", "wait", "delay", "manual") if k in st]
            if len(kinds) != 1:
                raise ValueError(f"{p.name}:{st['name']} 须且只能有 run/wait/delay/manual 之一")
            if st["name"] in names:
                raise ValueError(f"{p.name}: 步骤名重复 {st['name']}")
            names.add(st["name"])
        if "*" in wanted or item.get("combo", "") in wanted:
            items.append(item)
    return items


# ---------- 状态 ----------
def state_path(cfg: dict, item_id: str) -> Path:
    return Path(cfg["KBQ_STATE_DIR"]) / "items" / f"{item_id}.json"


def load_state(cfg: dict, item_id: str) -> dict:
    p = state_path(cfg, item_id)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {"status": "new", "steps": {}}


def save_state(cfg: dict, item_id: str, st: dict) -> None:
    p = state_path(cfg, item_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


# ---------- 锁 ----------
def _alive(pid: int) -> bool:
    if os.name == "nt":  # Windows 上 os.kill(pid, 0) 会发 CTRL_C，改用 OpenProcess 探测
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        ctypes.windll.kernel32.CloseHandle(h)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def acquire_lock(path: Path) -> bool:
    """同一时刻只跑一份；锁里的进程已不在（被杀）则接管。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                pid = int(path.read_text().strip() or 0)
            except (OSError, ValueError):
                pid = 0
            if pid and _alive(pid):
                return False
            path.unlink(missing_ok=True)
            continue
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    return False


# ---------- 执行 ----------
def summarize(output: str, patterns: list[str]) -> dict:
    """只取计数：行数、错误类别计数、按正则摘录的行（截断）。"""
    lines = output.splitlines()
    errs = Counter(m.group(1) for ln in lines for m in ERR_RE.finditer(ln))
    picked = [ln[:LINE_MAX] for ln in lines if any(re.search(p, ln) for p in patterns)] if patterns else []
    return {"lines": len(lines), "errors": dict(errs), "report": picked}


def sh(cmd: str, cwd: str, timeout: int, out_file: Path | None = None) -> tuple[int, str]:
    """超时连同子进程（整个进程组）一起杀掉，免得超时后后台残留与下一轮重跑并发。"""
    p = subprocess.Popen(cmd, shell=True, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace",
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"}, start_new_session=os.name != "nt")
    try:
        text = p.communicate(timeout=timeout)[0] or ""
        code = p.returncode
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(f"taskkill /F /T /PID {p.pid}", shell=True, capture_output=True)
        else:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        p.communicate()
        code, text = 124, f"TimeoutExpired {timeout}s"
    if out_file is not None:
        out_file.write_text(text, encoding="utf-8")
    return code, text


def append_manual(cfg: dict, item: dict, step: dict) -> None:
    p = Path(cfg["KBQ_KB_DIR"]) / cfg["KBQ_MANUAL_LIST"]
    p.parent.mkdir(parents=True, exist_ok=True)
    key = f"{item['id']}/{step['name']}"
    old = p.read_text(encoding="utf-8") if p.is_file() else "# 后补人工清单（上线后补，#1119 执行器自动追加）\n\n"
    if f"`{key}`" in old:
        return
    line = f"- `{key}` #{item['issue']} 组合 {item.get('combo', '-')}：{step['manual']}\n"
    p.write_text(old + line, encoding="utf-8")


def run_item(cfg: dict, item: dict, done_ids: set[str], now=time.time) -> str:
    """跑一个队列项，返回最终状态：done / waiting / blocked / failed / halted。"""
    st = load_state(cfg, item["id"])
    if st["status"] == "done":
        return "done"
    if st["status"] in ("halted", "failed"):
        # 挂起或失败后停住，不每轮重跑、不重复留言；人工核对后删掉状态文件里该步记录即续跑
        if st.get("halted_step") in st["steps"]:
            return st["status"]
        st.pop("halted_step", None)
    missing = [n for n in item.get("needs", []) if n not in done_ids]
    if missing:
        return "blocked"
    out_dir = Path(cfg["KBQ_STATE_DIR"]) / "out" / item["id"]
    out_dir.mkdir(parents=True, exist_ok=True)
    ph = placeholders(cfg, out_dir)
    cwd = cfg["KBQ_PLATFORM_DIR"]
    timeout = int(cfg["KBQ_STEP_TIMEOUT"])
    st["status"] = "running"
    prev_end = st.get("last_end")
    for step in item["steps"]:
        name = step["name"]
        rec = st["steps"].get(name, {})
        if rec.get("state") == "done":
            prev_end = rec.get("end", prev_end)
            continue
        if rec.get("state") == "started" and step.get("once"):
            ok = bool(step.get("check")) and sh(fill(step["check"], ph), cwd, timeout)[0] == 0
            if not ok:
                st["status"] = "halted"
                st["halted_step"] = name
                save_state(cfg, item["id"], st)
                comment(cfg, item["issue"], f"队列 {item['id']}：步骤 {name}（不可重复执行）上次中断，已挂起，请人工核对后删除状态文件中该步记录，下一轮自动续跑。")
                return "halted"
            rec.update(state="done", end=now(), note="check 通过，视为已完成")
            st["steps"][name] = rec
            save_state(cfg, item["id"], st)
            continue
        if "delay" in step:
            if prev_end is not None and now() - prev_end < float(step["delay"]):
                return _wait(cfg, item, st, name, step.get("label") or f"距上一步满 {step['delay']} 秒")
            st["steps"][name] = {"state": "done", "start": now(), "end": now()}
            save_state(cfg, item["id"], st)
            prev_end = now()
            continue
        if "wait" in step:
            if sh(fill(step["wait"], ph), cwd, timeout)[0] != 0:
                return _wait(cfg, item, st, name, step.get("label") or name)
            st["steps"][name] = {"state": "done", "start": now(), "end": now()}
            save_state(cfg, item["id"], st)
            prev_end = now()
            continue
        if "manual" in step:
            append_manual(cfg, item, step)
            st["steps"][name] = {"state": "done", "start": now(), "end": now(), "manual": True}
            save_state(cfg, item["id"], st)
            continue
        start = now()
        st["steps"][name] = {"state": "started", "start": start}
        st.pop("waiting", None)
        save_state(cfg, item["id"], st)
        code, text = sh(fill(step["run"], ph), cwd, timeout, out_dir / f"{name}.txt")
        rec = {"state": "done" if code == 0 or step.get("allow_fail") else "failed",
               "start": start, "end": now(), "code": code, **summarize(text, step.get("report", []))}
        st["steps"][name] = rec
        prev_end = rec["end"]
        st["last_end"] = prev_end
        save_state(cfg, item["id"], st)
        if rec["state"] == "failed":
            st["status"] = "failed"
            st["halted_step"] = name
            save_state(cfg, item["id"], st)
            comment(cfg, item["issue"], render_report(item, st))
            return "failed"
    st["status"] = "done"
    st.pop("waiting", None)
    save_state(cfg, item["id"], st)
    comment(cfg, item["issue"], render_report(item, st))
    move_done(cfg, item)
    return "done"


def _wait(cfg: dict, item: dict, st: dict, name: str, label: str) -> str:
    if st.get("waiting") != name:  # 同一等待只留一次言
        comment(cfg, item["issue"], f"队列 {item['id']}：等 {label}（步骤 {name}），条件满足后自动续跑。")
    st["status"] = "waiting"
    st["waiting"] = name
    save_state(cfg, item["id"], st)
    return "waiting"


def render_report(item: dict, st: dict) -> str:
    head = "完成" if st["status"] == "done" else "失败"
    lines = [f"**知识验证队列 {item['id']}：{head}**（#1119 执行器，只贴计数）", ""]
    lines.append("| 步骤 | 结果 | 耗时(秒) | 输出行数 | 错误类别 |")
    lines.append("|---|---|---|---|---|")
    manual = []
    for step in item["steps"]:
        r = st["steps"].get(step["name"], {})
        if r.get("manual"):
            manual.append(f"- {step['name']}：{step['manual']}（已记后补人工清单）")
        secs = round(r["end"] - r["start"]) if "end" in r and "start" in r else "-"
        errs = "、".join(f"{k} {v}" for k, v in sorted(r.get("errors", {}).items())) or "-"
        state = r.get("state", "未跑")
        if "code" in r:
            state += f"（退出码 {r['code']}）"
        lines.append(f"| {step['name']} | {state} | {secs} | {r.get('lines', '-')} | {errs} |")
    picked = [(s["name"], ln) for s in item["steps"] for ln in st["steps"].get(s["name"], {}).get("report", [])]
    if picked:
        lines += ["", "摘录（按执行单要求的计数行）：", "```"] + [f"[{n}] {ln}" for n, ln in picked] + ["```"]
    if manual:
        lines += ["", "后补人工："] + manual
    return "\n".join(lines)


def comment(cfg: dict, issue: int, body: str) -> None:
    log_dir = Path(cfg["KBQ_STATE_DIR"])
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(log_dir / "comments.log", "a", encoding="utf-8") as f:
        f.write(f"--- #{issue} {time.strftime('%Y-%m-%d %H:%M:%S')}\n{body}\n")
    if cfg.get("KBQ_GH") in ("", "-"):
        return
    cmd = [cfg["KBQ_GH"], "issue", "comment", str(issue), "--body-file", "-"]
    if cfg.get("KBQ_GH_REPO"):
        cmd += ["--repo", cfg["KBQ_GH_REPO"]]
    subprocess.run(cmd, input=body, text=True, encoding="utf-8", check=False, capture_output=True)


def move_done(cfg: dict, item: dict) -> None:
    """KBQ_GIT_PUSH=1 时把队列项挪到 done/ 并连同后补人工清单推送资料仓；默认只记本机状态。"""
    if cfg["KBQ_GIT_PUSH"] != "1":
        return
    kb = cfg["KBQ_KB_DIR"]
    q = f"{cfg['KBQ_QUEUE_SUBDIR']}/{item['_file']}"
    d = f"{cfg['KBQ_QUEUE_SUBDIR'].rsplit('/', 1)[0]}/done"
    for c in (f"mkdir -p {shlex.quote(d)}", f"git mv {shlex.quote(q)} {shlex.quote(d)}/",
              f"git add -A {shlex.quote(cfg['KBQ_MANUAL_LIST'])}",
              f"git commit -q -m {shlex.quote('#1119 队列项完成 ' + item['id'])}", "git push -q"):
        sh(c, kb, 120)


def run_queue(cfg: dict) -> dict:
    items = load_queue(Path(cfg["KBQ_KB_DIR"]) / cfg["KBQ_QUEUE_SUBDIR"], cfg["KBQ_COMBOS"])
    done = {p.stem for p in (Path(cfg["KBQ_STATE_DIR"]) / "items").glob("*.json")
             if json.loads(p.read_text(encoding="utf-8")).get("status") == "done"}
    result: dict[str, str] = {}
    progressed = True
    while progressed:  # 等待/阻塞的项不挡后面互不依赖的项；依赖刚完成的再跑一轮
        progressed = False
        for it in items:
            if result.get(it["id"]) in ("done", "failed", "halted", "waiting"):
                continue
            r = run_item(cfg, it, done)
            if r != result.get(it["id"]):
                result[it["id"]] = r
                if r == "done":
                    done.add(it["id"])
                    progressed = True
    return result


def mount_dir(cfg: dict) -> Path:
    """容器里 {D} 对应的宿主机目录：平台 .env 的 KB_DOWNLOADS_DIR（compose 默认 ./kb-downloads，相对平台目录）。"""
    plat = Path(cfg["KBQ_PLATFORM_DIR"])
    raw = load_config(plat / ".env", env={}).get("KB_DOWNLOADS_DIR") or "./kb-downloads"
    p = Path(raw).expanduser()
    return (p if p.is_absolute() else plat / p).resolve()


def pull(cfg: dict) -> bool:
    """拉资料仓与平台 main；平台有新提交则重建后端（启动时自动迁移到最新）。任一步失败返回 False。"""
    if sh("git pull -q --ff-only", cfg["KBQ_KB_DIR"], 300)[0] != 0:
        print("资料仓 git pull 失败")
        return False
    # #1182：队列项读 KBQ_KB_DIR，步骤里的 {D} 脚本却从容器挂载目录读；两者不是同一份时也要拉，否则跑的是旧脚本
    mount = mount_dir(cfg)
    if mount != Path(cfg["KBQ_KB_DIR"]).resolve():
        if (mount / ".git").exists():
            if sh("git pull -q --ff-only", str(mount), 300)[0] != 0:
                print("容器资料目录 git pull 失败")
                return False
        else:
            print(f"提示：容器资料目录 {mount} 不是资料仓工作副本，{{D}} 下的脚本可能不是最新；"
                  "建议把平台 .env 的 KB_DOWNLOADS_DIR 指到 KBQ_KB_DIR")
    plat = cfg["KBQ_PLATFORM_DIR"]
    before = sh("git rev-parse HEAD", plat, 60)[1].strip()
    if sh("git pull -q --ff-only origin main", plat, 300)[0] != 0:
        print("平台 git pull 失败")
        return False
    after = sh("git rev-parse HEAD", plat, 60)[1].strip()
    if before != after:
        proj = shlex.quote(cfg["KBQ_COMPOSE_PROJECT"])
        if sh(f"docker compose -p {proj} up -d --build backend worker", plat, 3600)[0] != 0:
            print("后端重建失败，本轮不跑队列")
            return False
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="六期 #1119：知识验证队列执行器")
    ap.add_argument("cmd", choices=["tick", "run", "status", "snapshot-export", "snapshot-restore"])
    ap.add_argument("--dir", help="快照目录（容器内路径，snapshot-* 用）")
    ap.add_argument("--sha256", help="snapshot-restore：导出时打印的清单哈希")
    a = ap.parse_args(argv)
    cfg = load_config()
    if a.cmd == "status":
        items = load_queue(Path(cfg["KBQ_KB_DIR"]) / cfg["KBQ_QUEUE_SUBDIR"], cfg["KBQ_COMBOS"])
        print(json.dumps({i["id"]: load_state(cfg, i["id"]).get("status") for i in items}, ensure_ascii=False))
        return 0
    if a.cmd.startswith("snapshot"):
        ph = placeholders(cfg, Path(cfg["KBQ_STATE_DIR"]))
        if not a.dir or (a.cmd == "snapshot-restore" and not a.sha256):
            ap.error("snapshot-export 需 --dir；snapshot-restore 需 --dir 与 --sha256")
        if a.cmd == "snapshot-export":
            cmd = f"{ph['B']} python -m app.cli kb-export {shlex.quote(a.dir)} --as {shlex.quote(ph['expert'])} --include-company"
        else:
            cmd = f"{ph['B']} python -m app.cli kb-import-export {shlex.quote(a.dir)} --sha256 {shlex.quote(a.sha256)} --as {shlex.quote(ph['expert'])}"
        code, text = sh(cmd, cfg["KBQ_PLATFORM_DIR"], 7200)
        print("\n".join(text.splitlines()[-5:]))
        return code
    lock = Path(cfg["KBQ_STATE_DIR"]) / "kbq.lock"
    if not acquire_lock(lock):
        print("已有一份在跑，退出")
        return 0
    try:
        if a.cmd == "tick" and not pull(cfg):
            return 1
        print(json.dumps(run_queue(cfg), ensure_ascii=False))
    finally:
        lock.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
