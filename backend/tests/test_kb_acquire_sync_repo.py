"""#1856：kb_acquire_sync 资料仓分叉 / 工作区脏时告警、另存、对齐；B25 下发包不在资料仓留下未推送的提交。

用真 git 仓（裸仓当 origin + 两个克隆：部署机、采集机）跑 scripts/kb_repo_sync.sh 的函数，
记录命令换成桩，只断言调用参数；另测 kb-sync-record 审计与指标。
"""
from __future__ import annotations

import os
import uuid
import shutil
import subprocess
from pathlib import Path

import pytest
from prometheus_client import generate_latest

from app.cli import main as cli_main
from app.core import audit_names, metrics
from app.core.db import SessionLocal
from app.services import ops

LIB = Path(__file__).resolve().parents[2] / "scripts" / "kb_repo_sync.sh"
BASH = shutil.which("bash") or "bash"
GIT = shutil.which("git") or "git"
ENV_ID = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
          "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}

needs_git = pytest.mark.skipif(not shutil.which("bash") or not shutil.which("git"), reason="需要 bash 与 git")


def _git(cwd: Path, *a: str) -> str:
    return subprocess.run([GIT, "-C", str(cwd), *a], check=True, capture_output=True, text=True,
                          env={**os.environ, **ENV_ID}).stdout.strip()


def _repos(tmp: Path) -> tuple[Path, Path]:
    origin = tmp / "origin.git"
    subprocess.run([GIT, "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    seed = tmp / "seed"
    subprocess.run([GIT, "clone", "-q", str(origin), str(seed)], check=True, capture_output=True)
    (seed / "dispatch").mkdir()
    (seed / "dispatch" / "old.json").write_text("{}\n", encoding="utf-8")
    (seed / "a.txt").write_text("a\n", encoding="utf-8")
    _git(seed, "add", "-A")
    _git(seed, "commit", "-q", "-m", "init")
    _git(seed, "push", "-q", "origin", "HEAD:main")
    deploy = tmp / "deploy"
    subprocess.run([GIT, "clone", "-q", str(origin), str(deploy)], check=True, capture_output=True)
    return seed, deploy


def _run(tmp: Path, body: str) -> subprocess.CompletedProcess:
    rec = (tmp / "rec.txt").as_posix()
    script = (f'set -euo pipefail\n. "{LIB.as_posix()}"\n'
              f'kb_sync_record() {{ echo "$*" >> "{rec}"; }}\n'
              f'KB_SYNC_REPO_STATE="{(tmp / "state").as_posix()}"\n{body}\n')
    return subprocess.run([BASH, "-c", script], capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, **ENV_ID})


def _rec(tmp: Path) -> list[str]:
    f = tmp / "rec.txt"
    return f.read_text(encoding="utf-8").splitlines() if f.exists() else []


@needs_git
def test_diverged_repo_saved_aligned_alerted_once(tmp_path):
    seed, deploy = _repos(tmp_path)
    (seed / "b.txt").write_text("b\n", encoding="utf-8")                   # origin 前进（采集机推了回传）
    _git(seed, "add", "-A")
    _git(seed, "commit", "-q", "-m", "collector")
    _git(seed, "push", "-q", "origin", "HEAD:main")
    (deploy / "dispatch" / "old.json").write_text("x" * 10 + "\n", encoding="utf-8")   # 本地没推送的提交
    _git(deploy, "commit", "-q", "-am", "local")
    (deploy / "a.txt").unlink()                                             # 工作区删文件
    (deploy / "keep.tmp").write_text("u\n", encoding="utf-8")               # 未跟踪文件
    local_head = _git(deploy, "rev-parse", "HEAD")
    stall = tmp_path / "stall"

    r = _run(tmp_path, f'kb_repo_align "{deploy.as_posix()}" "{stall.as_posix()}"')
    assert r.returncode == 0, r.stderr
    up = _git(deploy, "rev-parse", "origin/main")
    assert _git(deploy, "rev-parse", "HEAD") == up                         # 对齐
    assert (deploy / "a.txt").exists() and (deploy / "b.txt").exists()
    assert (deploy / "keep.tmp").exists()                                  # 未跟踪文件保留
    assert _git(deploy, "status", "--porcelain", "--untracked-files=no") == ""
    rec = _rec(tmp_path)
    assert len(rec) == 1 and rec[0].startswith("--state realign")
    assert "--ahead 1" in rec[0] and "--behind 1" in rec[0] and "--dirty 1" in rec[0]
    assert f"--head {local_head}" in rec[0] and f"--upstream {up}" in rec[0]
    bundles = list(stall.glob("*/stall.bundle"))
    assert len(bundles) == 1
    _git(deploy, "bundle", "verify", "-q", str(bundles[0]))
    heads = _git(deploy, "bundle", "list-heads", str(bundles[0]))
    assert local_head in heads and "worktree" in heads                    # 本地提交和工作区改动都另存了

    r = _run(tmp_path, f'kb_repo_align "{deploy.as_posix()}" "{stall.as_posix()}"')   # 下一轮照常
    assert r.returncode == 0, r.stderr
    assert len(_rec(tmp_path)) == 1                                        # 不重复告警
    assert "ok" in (tmp_path / "state").read_text(encoding="utf-8")


@needs_git
def test_fetch_failure_alerts_and_fails_then_recovers(tmp_path):
    _seed, deploy = _repos(tmp_path)
    good = _git(deploy, "remote", "get-url", "origin")
    _git(deploy, "remote", "set-url", "origin", (tmp_path / "missing.git").as_posix())
    stall = (tmp_path / "stall").as_posix()
    r = _run(tmp_path, f'kb_repo_align "{deploy.as_posix()}" "{stall}"')
    assert r.returncode != 0
    assert _rec(tmp_path) == ["--state fail --stage fetch"]
    _run(tmp_path, f'kb_repo_align "{deploy.as_posix()}" "{stall}" || true')
    assert len(_rec(tmp_path)) == 1                                        # 持续失败只告警一次
    _git(deploy, "remote", "set-url", "origin", good)
    r = _run(tmp_path, f'kb_repo_align "{deploy.as_posix()}" "{stall}"')
    assert r.returncode == 0, r.stderr
    assert _rec(tmp_path)[-1].startswith("--state ok")                     # 恢复记一条，告警解除


@needs_git
def test_publish_dispatch_leaves_no_local_commit(tmp_path):
    seed, deploy = _repos(tmp_path)
    (seed / "b.txt").write_text("b\n", encoding="utf-8")                   # 推送前 origin 被别人推进了
    _git(seed, "add", "-A")
    _git(seed, "commit", "-q", "-m", "collector")
    _git(seed, "push", "-q", "origin", "HEAD:main")
    pkg = tmp_path / "pkg.json"
    pkg.write_text('{"tasks": [1]}\n', encoding="utf-8")
    body = f'kb_repo_publish "{deploy.as_posix()}" dispatch/20261220-h.json "{pkg.as_posix()}" "B25 下发包"'
    r = _run(tmp_path, body)
    assert r.returncode == 0, r.stderr
    assert "已推送" in r.stdout
    assert _git(deploy, "show", "origin/main:dispatch/20261220-h.json") == '{"tasks": [1]}'
    assert _git(deploy, "show", "origin/main:b.txt") == "b"                 # 没覆盖别人的提交
    assert _git(deploy, "rev-parse", "HEAD") == _git(deploy, "rev-parse", "origin/main")   # 本地不领先
    assert _git(deploy, "status", "--porcelain") == ""
    r = _run(tmp_path, body)                                               # 同一天同内容不重复提交
    assert r.returncode == 0 and "无变化" in r.stdout
    assert _git(deploy, "rev-list", "--count", "origin/main") == "3"


def test_kb_sync_record_audit_and_metrics():
    assert all(a in audit_names.NAMES for a in ("kb.sync.ok", "kb.sync.realign", "kb.sync.fail"))
    head, up = "a" * 40, "b" * 40
    assert cli_main(["kb-sync-record", "--state", "realign", "--ahead", "1", "--behind", "8", "--dirty", "3",
                     "--head", head, "--upstream", up, "--saved", "20261220T000000Z-aaaaaaaaaaaa"]) == 0
    assert cli_main(["kb-sync-record", "--state", "fail", "--stage", "fetch"]) == 0
    with SessionLocal() as db:
        last = ops.kb_sync_last(db)
    assert last["realign"] is not None and last["fail"] is not None and last["fail"] >= last["realign"]
    metrics.register_state_collector()
    text = generate_latest(metrics.REGISTRY).decode()
    assert 'cp_kb_sync_last_timestamp_seconds{state="fail"}' in text
    assert 'cp_kb_sync_last_timestamp_seconds{state="realign"}' in text
    with pytest.raises(SystemExit):
        cli_main(["kb-sync-record", "--state", "realign", "--head", "not-a-hash"])


def test_sync_script_uses_align_and_publish():
    """同步脚本不再直接 pull --ff-only（失败静默退出），也不在资料仓工作区提交下发包。"""
    s = (LIB.parent / "kb_acquire_sync.sh").read_text(encoding="utf-8")
    assert "pull -q --ff-only" not in s and 'git -C "$KB_REPO" commit' not in s
    assert 'kb_repo_align "$KB_REPO"' in s and "kb_repo_publish" in s and "kb-sync-record" in s


@needs_git
def test_return_batch_fail_alerts_after_three_then_pauses(tmp_path):
    """#2100：同一回传批次连续失败满 3 次记 kb.sync.fail（阶段 import）告警一次，之后暂停重试；重传（清单变了）再试，成功记已完成。"""
    repo = tmp_path / "repo"
    for b in ("bad", "good"):
        (repo / "sources" / "returns" / b).mkdir(parents=True)
        (repo / "sources" / "returns" / b / "manifest.json").write_text("{}\n", encoding="utf-8")
    calls = (tmp_path / "calls.txt").as_posix()
    state = (tmp_path / "done").as_posix()
    body = (f'cli() {{ echo "$2" >> "{calls}"; case "$2" in */bad) return 1;; esac; }}\n'
            f'kb_returns_import "{repo.as_posix()}" "{state}" /srv/k op')
    for _ in range(5):
        r = _run(tmp_path, body)
        assert r.returncode == 0, r.stderr
    called = (tmp_path / "calls.txt").read_text(encoding="utf-8").splitlines()
    assert called.count("/srv/k/sources/returns/bad") == 3 and called.count("/srv/k/sources/returns/good") == 1
    assert _rec(tmp_path) == ["--state fail --stage import --batch bad"]           # 只告警一次
    assert (tmp_path / "done").read_text(encoding="utf-8").split() == ["good"]
    (repo / "sources" / "returns" / "bad" / "manifest.json").write_text('{"v": 2}\n', encoding="utf-8")
    body = body.replace("case \"$2\" in */bad) return 1;; esac; ", "")
    assert _run(tmp_path, body).returncode == 0
    assert (tmp_path / "done").read_text(encoding="utf-8").split() == ["good", "bad"]
    assert (tmp_path / "done.fail").read_text(encoding="utf-8") == ""


def test_kb_sync_record_batch_id():
    assert cli_main(["kb-sync-record", "--state", "fail", "--stage", "import", "--batch", "20261220-301e537e-p10"]) == 0
    assert cli_main(["kb-sync-record", "--state", "fail", "--stage", "import", "--batch", "../x y"]) == 1


def test_return_batch_paused_opens_alarm_card_and_success_resolves():
    """#2099：回传批次连败暂停时推入库报警卡（写批次号与原因），该批之后导入成功自动关卡；同一批重复告警不重复开卡。"""
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.models import KbAlarm

    b = f"20261224-{uuid.uuid4().hex[:8]}-p1"
    with SessionLocal() as db:                       # 别的用例留下的卡先关掉
        for a in db.scalars(select(KbAlarm).where(KbAlarm.kind == "return_stuck", KbAlarm.status == "open")):
            a.status = "resolved"
        db.commit()
    for _ in range(2):
        assert cli_main(["kb-sync-record", "--state", "fail", "--stage", "import", "--batch", b]) == 0
    with SessionLocal() as db:
        cards = [a for a in db.scalars(select(KbAlarm).where(KbAlarm.kind == "return_stuck", KbAlarm.status == "open"))
                 if b in (a.batches or [])]
        assert len(cards) == 1 and "暂停" in cards[0].counts["reason"]
    assert cli_main(["kb-sync-record", "--state", "ok", "--stage", "import", "--batch", b]) == 0
    with SessionLocal() as db:
        assert db.get(KbAlarm, cards[0].id).status == "resolved"


@needs_git
def test_return_batch_success_after_failures_records_ok(tmp_path):
    """#2099：同一批失败过、之后导入成功 → 记 kb-sync-record ok（阶段 import）关报警卡；从没失败过的不记。"""
    repo = tmp_path / "repo"
    (repo / "sources" / "returns" / "b1").mkdir(parents=True)
    (repo / "sources" / "returns" / "b1" / "manifest.json").write_text("{}\n", encoding="utf-8")
    (repo / "sources" / "returns" / "b2").mkdir(parents=True)
    (repo / "sources" / "returns" / "b2" / "manifest.json").write_text("{}\n", encoding="utf-8")
    flag = tmp_path / "fail_once"
    flag.write_text("x", encoding="utf-8")
    state = (tmp_path / "done").as_posix()
    body = (f'cli() {{ case "$2" in */b1) [ -f "{flag.as_posix()}" ] && rm "{flag.as_posix()}" && return 1;; esac; return 0; }}\n'
            f'kb_returns_import "{repo.as_posix()}" "{state}" /srv/k op')
    assert _run(tmp_path, body).returncode == 0
    assert _run(tmp_path, body).returncode == 0
    assert _rec(tmp_path) == ["--state ok --stage import --batch b1"]
