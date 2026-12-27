"""#2095：试用机每日知识快照（scripts/kb_snapshot.sh）。

12-13 #1391 后端 /tmp 改成内存盘后 `docker compose cp` 读不到 tmpfs 里的导出目录，快照自 12-14 起天天失败。
脚本改为在容器里打 tar 流式取出；任何一次失败都记 kb.snapshot.fail 审计并调告警命令（发统筹群），成功记 kb.snapshot.ok。
docker compose 换成桩（KB_SNAPSHOT_DC），资料仓用真 git 仓（裸仓当 origin）。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from prometheus_client import generate_latest

from app.cli import main as cli_main
from app.core import audit_names, metrics
from app.core.db import SessionLocal
from app.services import ops

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "kb_snapshot.sh"
BASH = shutil.which("bash") or "bash"
GIT = shutil.which("git") or "git"
ENV_ID = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
          "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
needs_git = pytest.mark.skipif(not shutil.which("bash") or not shutil.which("git") or not shutil.which("tar"),
                               reason="需要 bash、git 与 tar")

# docker compose 桩：只认脚本会用到的几种调用；STUB_FAIL=export|copy 模拟该阶段失败
STUB = r'''#!/usr/bin/env bash
shift 3   # exec -T backend
case "$*" in
  "python -m app.cli kb-snapshot-record"*) echo "${*:5}" >> "$STUB_REC"; exit 0;;
  "python -m app.cli kb-snapshot-last-ok") [ -n "$STUB_DOWN" ] && exit 1; echo "${STUB_LAST_OK:-0}"; exit 0;;
  "rm -rf "*) exit 0;;
  "python -m app.cli kb-export "*) [ "$STUB_FAIL" = export ] && { echo "没有这个账号" >&2; exit 1; }
     echo "导出 3 条到 $4"; echo "清单哈希：abc"; exit 0;;
  "tar -C "*) [ "$STUB_FAIL" = copy ] && { echo "tar: 没有那个文件或目录" >&2; exit 2; }
     tar -C "$STUB_SRC" -cf - .; exit 0;;
esac
echo "桩不认识：$*" >&2; exit 9
'''


def _setup(tmp: Path) -> dict[str, str]:
    origin = tmp / "origin.git"
    subprocess.run([GIT, "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    repo = tmp / "kb"
    subprocess.run([GIT, "clone", "-q", str(origin), str(repo)], check=True, capture_output=True)
    (repo / "README").write_text("r\n", encoding="utf-8")
    for a in (["add", "-A"], ["commit", "-q", "-m", "init"], ["push", "-q", "origin", "HEAD:main"]):
        subprocess.run([GIT, "-C", str(repo), *a], check=True, capture_output=True, env={**os.environ, **ENV_ID})
    src = tmp / "src"
    (src / "items").mkdir(parents=True)
    (src / "manifest.json").write_text('{"n": 3}\n', encoding="utf-8")
    (src / "items" / "a.md").write_text("公开条目\n", encoding="utf-8")
    stub = tmp / "dc.sh"
    stub.write_text(STUB, encoding="utf-8", newline="\n")
    alert = tmp / "alert.sh"
    alert.write_text(f'#!/usr/bin/env bash\necho "$1" >> "{(tmp / "alerts.txt").as_posix()}"\n',
                     encoding="utf-8", newline="\n")
    return {**os.environ, **ENV_ID, "KB_REPO": repo.as_posix(), "KB_EXPORT_AS": "kbadmin",
            "KB_SNAPSHOT_DC": f"bash {stub.as_posix()}",
            "KB_SNAPSHOT_ALERT_CMD": f"bash {alert.as_posix()}",
            "KB_SNAPSHOT_LOCK": (tmp / "lock").as_posix(),
            "KB_SNAPSHOT_STALE_STAMP": (tmp / "stale").as_posix(), "KB_SNAPSHOT_ENV": (tmp / "none.env").as_posix(),
            "STUB_REC": (tmp / "rec.txt").as_posix(), "STUB_SRC": src.as_posix(), "STUB_FAIL": ""}


def _run(env: dict[str, str], *args: str, **over: str) -> subprocess.CompletedProcess:
    return subprocess.run([BASH, SCRIPT.as_posix(), *args], capture_output=True, text=True, encoding="utf-8",
                          env={**env, **over})


def _lines(p: Path) -> list[str]:
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


def _origin_files(tmp: Path) -> list[str]:
    return subprocess.run([GIT, "-c", "core.quotepath=false", "--git-dir", str(tmp / "origin.git"), "ls-tree", "-r",
                           "--name-only", "main"], check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout.split()


@needs_git
def test_snapshot_streams_out_of_container_and_pushes(tmp_path: Path) -> None:
    env = _setup(tmp_path)
    r = _run(env)
    assert r.returncode == 0, r.stderr + r.stdout
    files = _origin_files(tmp_path)
    assert {"exports/trial-snapshot/manifest.json", "exports/trial-snapshot/items/a.md",
            "exports/trial-snapshot/导出说明.txt"} <= set(files)
    assert _lines(tmp_path / "rec.txt") == ["--state ok --count 3"]
    assert _lines(tmp_path / "alerts.txt") == []
    # 部署机资料仓工作区不动（#1856 只读只拉取：不留本地提交，不被 kb_repo_align 当分叉）
    st = subprocess.run([GIT, "-C", env["KB_REPO"], "status", "--porcelain"], capture_output=True, text=True).stdout
    assert st == ""
    assert subprocess.run([GIT, "-C", env["KB_REPO"], "log", "--oneline"], capture_output=True,
                          text=True).stdout.count("\n") == 1
    # 内容不变再跑一次（导出说明只有日期会变，不算变化）→ 不提交
    r2 = _run(env)
    assert r2.returncode == 0 and "无变化" in r2.stdout


@needs_git
@pytest.mark.parametrize("stage", ["export", "copy"])
def test_snapshot_failure_records_and_alerts_every_time(tmp_path: Path, stage: str) -> None:
    env = _setup(tmp_path)
    for _ in range(2):   # 连续 1 次失败即告警，第二天仍失败照样再发
        r = _run(env, STUB_FAIL=stage)
        assert r.returncode == 2
    assert _lines(tmp_path / "rec.txt") == [f"--state fail --stage {stage}"] * 2
    alerts = _lines(tmp_path / "alerts.txt")
    assert len(alerts) == 2 and all(f"阶段 {stage}" in a and "知识快照失败" in a for a in alerts)
    assert "exports/trial-snapshot/manifest.json" not in _origin_files(tmp_path)


@needs_git
def test_snapshot_push_failure_alerts(tmp_path: Path) -> None:
    env = _setup(tmp_path)
    subprocess.run([GIT, "-C", env["KB_REPO"], "remote", "set-url", "origin", (tmp_path / "gone.git").as_posix()],
                   check=True)
    r = _run(env)
    assert r.returncode == 2
    assert _lines(tmp_path / "rec.txt")[-1] == "--state fail --stage push"
    assert "阶段 push" in _lines(tmp_path / "alerts.txt")[-1]


def test_kb_snapshot_record_audit_and_metric() -> None:
    assert cli_main(["kb-snapshot-record", "--state", "fail", "--stage", "copy"]) == 0
    with SessionLocal() as db:
        last = ops.kb_snapshot_last(db)
    assert last["fail"] is not None
    assert audit_names.NAMES["kb.snapshot.fail"] == "知识快照失败"
    assert cli_main(["kb-snapshot-record", "--state", "ok", "--count", "7"]) == 0
    with SessionLocal() as db:
        last = ops.kb_snapshot_last(db)
    assert last["ok"] is not None and last["ok"] >= last["fail"]
    text = generate_latest(metrics.REGISTRY).decode()
    assert 'cp_kb_snapshot_last_timestamp_seconds{state="ok"}' in text
    assert 'cp_kb_snapshot_last_timestamp_seconds{state="fail"}' in text


@needs_git
def test_snapshot_alert_has_no_error_text(tmp_path: Path) -> None:
    env = _setup(tmp_path)
    r = _run(env, STUB_FAIL="export")
    assert r.returncode == 2
    assert "没有这个账号" in r.stderr   # 原因细节只进本地日志
    alert = _lines(tmp_path / "alerts.txt")[-1]
    assert "没有这个账号" not in alert and "阶段 export" in alert


@needs_git
@pytest.mark.parametrize("sub", ["../evil", "a/../../b", "/abs/path", ".."])
def test_snapshot_rejects_unsafe_subdir(tmp_path: Path, sub: str) -> None:
    env = _setup(tmp_path)
    r = _run(env, KB_SNAPSHOT_SUBDIR=sub)
    assert r.returncode == 2
    assert "阶段 config" in _lines(tmp_path / "alerts.txt")[-1]
    assert "exports/trial-snapshot/manifest.json" not in _origin_files(tmp_path)


# #2181：没有 Alertmanager，Prometheus 的 26 小时规则送不到群；关机错过 cron 后由每小时 --check 补报并补跑一次
@needs_git
def test_check_stale_alerts_once_and_catches_up(tmp_path: Path) -> None:
    env = _setup(tmp_path)
    old = str(int(time.time()) - 32 * 3600)
    r = _run(env, "--check", STUB_LAST_OK=old)
    assert r.returncode == 0, r.stderr + r.stdout
    alerts = _lines(tmp_path / "alerts.txt")
    assert len(alerts) == 1 and "超过 26 小时" in alerts[0] and "已自动补跑" in alerts[0]
    assert _lines(tmp_path / "rec.txt") == ["--state ok --count 3"]          # 补跑成功
    assert "exports/trial-snapshot/manifest.json" in _origin_files(tmp_path)
    # 同一段停摆（上次成功时间没变）下一小时不重复报、不重复补跑
    r2 = _run(env, "--check", STUB_LAST_OK=old)
    assert r2.returncode == 0 and len(_lines(tmp_path / "alerts.txt")) == 1
    assert len(_lines(tmp_path / "rec.txt")) == 1


@needs_git
@pytest.mark.parametrize("over", [{"STUB_LAST_OK": "fresh"}, {"STUB_LAST_OK": "0"}, {"STUB_DOWN": "1"}])
def test_check_quiet_when_fresh_never_or_backend_down(tmp_path: Path, over: dict[str, str]) -> None:
    env = _setup(tmp_path)
    if over.get("STUB_LAST_OK") == "fresh":   # 内容无变化不提交也记 ok，时间戳照样新 → 不误报
        over = {"STUB_LAST_OK": str(int(time.time()) - 3600)}
    r = _run(env, "--check", **over)
    assert r.returncode == 0, r.stderr + r.stdout
    assert _lines(tmp_path / "alerts.txt") == [] and _lines(tmp_path / "rec.txt") == []


def test_kb_snapshot_last_ok_cli(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main(["kb-snapshot-record", "--state", "ok", "--count", "2"]) == 0
    capsys.readouterr()
    assert cli_main(["kb-snapshot-last-ok"]) == 0
    assert abs(int(capsys.readouterr().out.strip()) - time.time()) < 300
