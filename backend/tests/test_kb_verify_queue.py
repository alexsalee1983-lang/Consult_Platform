"""六期 #1119：知识验证队列执行器——队列解析、断点续跑、锁、等待、后补人工、只回报计数。"""
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("kb_verify_queue", ROOT / "scripts" / "kb_verify_queue.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


kq = _load()


@pytest.fixture
def env(tmp_path):
    kb = tmp_path / "kb"
    q = kb / "ops/b22/queue"
    q.mkdir(parents=True)
    helper = tmp_path / "h.py"
    helper.write_text(
        "import sys, pathlib\n"
        "p = pathlib.Path(sys.argv[1]); p.write_text(p.read_text() + sys.argv[2] + '\\n' if p.exists() else sys.argv[2] + '\\n')\n"
        "print('[MLPS] 条款 12/30'); print('秘密原文不该出现'); print('ValueError: x')\n"
        "sys.exit(int(sys.argv[3]) if len(sys.argv) > 3 else 0)\n",
        encoding="utf-8",
    )
    cfg = kq.load_config(tmp_path / "none.env", env={
        "KBQ_KB_DIR": str(kb), "KBQ_STATE_DIR": str(tmp_path / "state"), "KBQ_PLATFORM_DIR": str(tmp_path),
        "KBQ_GH": "-", "KBQ_COMBOS": "*",
    })
    log = tmp_path / "calls.txt"

    def cmd(tag: str, code: int = 0) -> str:
        return f'"{sys.executable}" "{helper}" "{log}" {tag} {code}'

    def put(name: str, item: dict) -> None:
        (q / f"{name}.json").write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")

    def calls() -> list[str]:
        return log.read_text().split() if log.exists() else []

    return cfg, put, cmd, calls, kb


def test_queue_validation_and_combo_filter(env):
    cfg, put, cmd, _, kb = env
    put("a", {"issue": 1, "combo": "soc-bank", "steps": [{"run": cmd("a")}]})
    put("b", {"issue": 2, "combo": "ire-pwr", "steps": [{"run": cmd("b")}]})
    qdir = kb / "ops/b22/queue"
    assert [i["id"] for i in kq.load_queue(qdir, "soc-bank")] == ["a"]
    assert [i["id"] for i in kq.load_queue(qdir, "*")] == ["a", "b"]
    put("c", {"issue": 3, "steps": [{"run": "x", "wait": "y"}]})
    with pytest.raises(ValueError):
        kq.load_queue(qdir, "*")


def test_resume_from_breakpoint_reruns_only_unfinished(env):
    cfg, put, cmd, calls, _ = env
    put("run947", {"issue": 947, "steps": [
        {"name": "s1", "run": cmd("s1")},
        {"name": "s2", "run": cmd("s2")},
        {"name": "s3", "run": cmd("s3")},
    ]})
    # 模拟上次 s1 完成、s2 跑到一半进程被杀
    kq.save_state(cfg, "run947", {"status": "running", "steps": {
        "s1": {"state": "done", "start": 1, "end": 2},
        "s2": {"state": "started", "start": 3},
    }})
    assert kq.run_queue(cfg) == {"run947": "done"}
    assert calls() == ["s2", "s3"]
    assert kq.run_queue(cfg) == {"run947": "done"}  # 再跑不重复
    assert calls() == ["s2", "s3"]


def test_once_step_interrupted_halts_instead_of_rerunning(env):
    cfg, put, cmd, calls, _ = env
    put("x", {"issue": 9, "steps": [{"name": "yes", "run": cmd("yes"), "once": True}]})
    kq.save_state(cfg, "x", {"status": "running", "steps": {"yes": {"state": "started", "start": 1}}})
    assert kq.run_queue(cfg) == {"x": "halted"}
    assert calls() == []
    put("y", {"issue": 9, "steps": [{"name": "yes", "run": cmd("yes"), "once": True, "check": cmd("chk")}]})
    kq.save_state(cfg, "y", {"status": "running", "steps": {"yes": {"state": "started", "start": 1}}})
    assert kq.run_queue(cfg)["y"] == "done"
    assert calls() == ["chk"]


def test_wait_suspends_without_blocking_independent_items(env):
    cfg, put, cmd, calls, _ = env
    put("a", {"issue": 1, "steps": [{"name": "w", "wait": cmd("w", 1), "label": "kb.agent_review 跑完"},
                                     {"name": "after", "run": cmd("after")}]})
    put("b", {"issue": 2, "needs": ["c"], "steps": [{"run": cmd("b")}]})
    put("c", {"issue": 3, "steps": [{"run": cmd("c")}]})
    assert kq.run_queue(cfg) == {"a": "waiting", "b": "done", "c": "done"}
    assert calls() == ["w", "c", "b"]
    log = (Path(cfg["KBQ_STATE_DIR"]) / "comments.log").read_text(encoding="utf-8")
    assert log.count("等 kb.agent_review 跑完") == 1
    kq.run_queue(cfg)  # 仍未满足：不重复留言
    assert (Path(cfg["KBQ_STATE_DIR"]) / "comments.log").read_text(encoding="utf-8").count("等 kb.agent_review") == 1


def test_delay_window(env):
    cfg, put, cmd, calls, _ = env
    put("a", {"issue": 1, "steps": [{"name": "u1", "run": cmd("u1")}, {"name": "gap", "delay": 3600},
                                     {"name": "u2", "run": cmd("u2")}]})
    assert kq.run_queue(cfg) == {"a": "waiting"}
    st = kq.load_state(cfg, "a")
    st["last_end"] -= 4000
    st["steps"]["u1"]["end"] -= 4000
    kq.save_state(cfg, "a", st)
    assert kq.run_queue(cfg) == {"a": "done"}
    assert calls() == ["u1", "u2"]


def test_manual_step_recorded_and_not_waited(env):
    cfg, put, cmd, calls, kb = env
    item = {"issue": 1043, "combo": "soc-pwr", "steps": [{"name": "ok46", "manual": "知识专家2 成批认可 46 条"},
                                                         {"name": "diag", "run": cmd("diag")}]}
    put("r", item)
    assert kq.run_queue(cfg) == {"r": "done"}
    text = (kb / "ops/b22/后补人工清单.md").read_text(encoding="utf-8")
    assert "`r/ok46` #1043 组合 soc-pwr" in text
    kq.append_manual(cfg, {**item, "id": "r"}, item["steps"][0])
    assert (kb / "ops/b22/后补人工清单.md").read_text(encoding="utf-8").count("r/ok46") == 1


def test_report_counts_only_and_timings(env):
    cfg, put, cmd, _, _ = env
    put("r", {"issue": 5, "steps": [{"name": "d", "run": cmd("d"), "report": [r"^\[MLPS\]"]}]})
    kq.run_queue(cfg)
    st = kq.load_state(cfg, "r")
    body = kq.render_report({"id": "r", "steps": [{"name": "d"}]}, st)
    assert "[MLPS] 条款 12/30" in body and "ValueError 1" in body
    assert "秘密原文" not in body
    assert "耗时" in body and st["steps"]["d"]["end"] >= st["steps"]["d"]["start"]


def test_failed_step_stops_item(env):
    cfg, put, cmd, calls, _ = env
    put("f", {"issue": 1, "steps": [{"name": "bad", "run": cmd("bad", 2)}, {"name": "n", "run": cmd("n")}]})
    assert kq.run_queue(cfg) == {"f": "failed"}
    assert calls() == ["bad"]


def test_lock_single_instance_and_stale_takeover(tmp_path):
    lock = tmp_path / "k.lock"
    assert kq.acquire_lock(lock)
    assert not kq.acquire_lock(lock)  # 本进程还活着
    lock.write_text("999999999")  # 被杀进程留下的锁
    assert kq.acquire_lock(lock)
    assert lock.read_text() == str(os.getpid())


def test_halted_resumes_after_step_record_removed(env):
    cfg, put, cmd, calls, _ = env
    put("x", {"issue": 9, "steps": [{"name": "yes", "run": cmd("yes"), "once": True}]})
    kq.save_state(cfg, "x", {"status": "running", "steps": {"yes": {"state": "started", "start": 1}}})
    assert kq.run_queue(cfg) == {"x": "halted"}
    assert kq.run_queue(cfg) == {"x": "halted"}  # 没人处理前一直挂着
    st = kq.load_state(cfg, "x")
    del st["steps"]["yes"]  # 人工核对后按留言删掉该步记录
    kq.save_state(cfg, "x", st)
    assert kq.run_queue(cfg) == {"x": "done"}
    assert calls() == ["yes"]


def test_failed_step_not_rerun_each_tick_until_cleared(env, monkeypatch):
    cfg, put, cmd, calls, _ = env
    put("f", {"issue": 1, "steps": [{"name": "bad", "run": cmd("bad", 2)}, {"name": "n", "run": cmd("n")}]})
    sent: list[str] = []
    monkeypatch.setattr(kq, "comment", lambda c, issue, body: sent.append(body))
    assert kq.run_queue(cfg) == {"f": "failed"}
    assert kq.run_queue(cfg) == {"f": "failed"}  # 下一轮不重跑、不重复留言
    assert calls() == ["bad"] and len(sent) == 1
    st = kq.load_state(cfg, "f")
    del st["steps"]["bad"]
    kq.save_state(cfg, "f", st)
    assert kq.run_queue(cfg) == {"f": "failed"}  # 清除后重跑一次（仍失败）
    assert calls() == ["bad", "bad"]


def test_pull_failure_reported(env):
    cfg, *_ = env  # 资料仓目录不是 git 仓库，git pull 失败
    assert kq.pull(cfg) is False


@pytest.mark.skipif(os.name == "nt", reason="进程组只在 POSIX 测")
def test_timeout_kills_child_processes(tmp_path):
    flag = tmp_path / "late.txt"
    child = f"import time; time.sleep(2); open({str(flag)!r}, 'w').write('x')"
    script = tmp_path / "parent.py"
    script.write_text(f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(30)")
    code, _ = kq.sh(f'"{sys.executable}" "{script}"', str(tmp_path), 1)
    assert code == 124
    import time
    time.sleep(3)
    assert not flag.exists()


def _record_sh(monkeypatch) -> list[tuple[str, str]]:
    seen: list[tuple[str, str]] = []

    def fake(cmd: str, cwd: str, timeout: int, out_file=None):
        seen.append((cmd, str(Path(cwd).resolve())))
        return 0, "abc\n"

    monkeypatch.setattr(kq, "sh", fake)
    return seen


def test_pull_also_syncs_container_mount_clone(env, tmp_path, monkeypatch):
    # 容器里 {D} 挂的是平台 .env 的 KB_DOWNLOADS_DIR；它是另一份资料仓克隆时也要拉，否则 {D} 下诊断脚本是旧的
    cfg, *_ = env
    mount = tmp_path / "kb-downloads"
    (mount / ".git").mkdir(parents=True)
    (tmp_path / ".env").write_text("KB_DOWNLOADS_DIR=./kb-downloads\n", encoding="utf-8")
    seen = _record_sh(monkeypatch)
    assert kq.pull(cfg) is True
    pulled = [cwd for cmd, cwd in seen if cmd.startswith("git pull") and "origin main" not in cmd]
    assert pulled == [str(Path(cfg["KBQ_KB_DIR"]).resolve()), str(mount.resolve())]


def test_pull_same_mount_dir_pulled_once(env, monkeypatch):
    cfg, *_ = env
    Path(cfg["KBQ_PLATFORM_DIR"], ".env").write_text(f"KB_DOWNLOADS_DIR={cfg['KBQ_KB_DIR']}\n", encoding="utf-8")
    seen = _record_sh(monkeypatch)
    assert kq.pull(cfg) is True
    assert sum(cmd.startswith("git pull") and "origin main" not in cmd for cmd, _ in seen) == 1


def test_pull_mount_clone_failure_stops_tick(env, tmp_path, monkeypatch):
    # 挂载目录拉不下来就不跑队列：宁可停下报错，也不用旧诊断脚本给出误导结果
    cfg, *_ = env
    mount = tmp_path / "kb-downloads"
    (mount / ".git").mkdir(parents=True)
    (tmp_path / ".env").write_text("KB_DOWNLOADS_DIR=./kb-downloads\n", encoding="utf-8")
    seen: list[str] = []

    def fake(cmd: str, cwd: str, timeout: int, out_file=None):
        seen.append(cmd)
        return (1, "") if Path(cwd).resolve() == mount.resolve() else (0, "abc\n")

    monkeypatch.setattr(kq, "sh", fake)
    assert kq.pull(cfg) is False
    assert not any("origin main" in c for c in seen)
