"""#1031：worker 心跳独立线程、启动扫描延后；测试机起跑前等 worker 心跳、冒烟投料放宽、每晚回归接模拟模型。"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from app import worker

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


class _FakeRedis:
    def __init__(self) -> None:
        self.sets: list[str] = []

    def set(self, key: str, value: int, ex: int) -> None:  # noqa: ARG002
        self.sets.append(key)

    def delete(self, key: str) -> None:  # noqa: ARG002
        pass


def test_heartbeat_thread_keeps_beating_while_main_loop_blocked(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker, "ALIVE_FILE", tmp_path / "alive")
    r = _FakeRedis()
    stop = worker.start_heartbeat(r, "w-hb", interval=0.02)
    try:
        time.sleep(0.2)   # 主循环卡在长任务里，心跳照常续
        assert len(r.sets) >= 3 and set(r.sets) == {worker.HEARTBEAT_PREFIX + "w-hb"}
    finally:
        stop.set()
    time.sleep(0.05)
    n = len(r.sets)
    time.sleep(0.1)
    assert len(r.sets) == n   # 停止后不再续


def test_startup_defers_scan_jobs_until_grace(monkeypatch) -> None:
    """启动时先写心跳、处理用户任务，每日/每周/复查扫描（会排 kb.trial_calibration 等长任务）等宽限期后再排。"""
    calls: list[str] = []
    for name in ("_sync_runtime_config", "_scan_due", "_scan_selfeval", "_scan_loops", "_scan_reconfirm",
                 "_auto_flow", "_verify_audit"):
        monkeypatch.setattr(worker, name, lambda: None)
    for name in ("_daily", "_weekly", "_scan_recheck", "_scan_ingest"):
        monkeypatch.setattr(worker, name, lambda n=name: calls.append(n))
    monkeypatch.setattr(worker, "_redis", lambda: None)
    monkeypatch.setattr(worker.metrics, "start_server", lambda port: None)
    monkeypatch.setattr(worker.jobs, "run_once", lambda db, wid, lane=None: calls.append(f"run_once:{lane}"))
    monkeypatch.setattr(worker, "start_long_lane", lambda wid: _Ev())   # #1927 长任务道线程另测（test_job_lanes）
    monkeypatch.setattr(worker, "start_fill_lanes", lambda wid: [])     # #2106 补全道线程另测（test_job_lanes）
    monkeypatch.setattr(worker, "start_bulk_lanes", lambda wid: [])   # #2110 批量道线程另测（test_jobs_2110）
    monkeypatch.setattr(worker, "start_heartbeat", lambda r, wid, interval=0: _Ev())
    monkeypatch.setattr(worker, "STARTUP_GRACE_SECONDS", 120)

    def _wait(r) -> None:  # noqa: ARG001
        worker._stop = True

    monkeypatch.setattr(worker, "_wait", _wait)
    monkeypatch.setattr(worker, "_stop", False)
    worker.main()
    assert calls == ["run_once:short"]   # 首轮不排扫描类任务，先领用户任务

    calls.clear()
    monkeypatch.setattr(worker, "STARTUP_GRACE_SECONDS", 0)
    monkeypatch.setattr(worker, "_stop", False)
    worker.main()
    assert calls[:4] == ["_scan_ingest", "_daily", "_weekly", "_scan_recheck"] and calls[-1] == "run_once:short"


def test_ingest_scan_runs_every_interval(monkeypatch) -> None:
    """#1928：入库扫描按 KB_INGEST_SCAN_SECONDS 周期跑（不等每日），每轮到期就扫一次。"""
    calls: list[str] = []
    for name in ("_sync_runtime_config", "_scan_due", "_scan_selfeval", "_scan_loops", "_scan_kb_remind",
                 "_scan_reconfirm", "_auto_flow", "_verify_audit", "_release_model_jobs", "_scan_tasks",
                 "_scan_assign", "_daily", "_weekly", "_scan_recheck", "_scan_auto_renew"):
        monkeypatch.setattr(worker, name, lambda: None)
    monkeypatch.setattr(worker, "_scan_ingest", lambda: calls.append("ingest"))
    monkeypatch.setattr(worker, "_redis", lambda: None)
    monkeypatch.setattr(worker.metrics, "start_server", lambda port: None)
    monkeypatch.setattr(worker.jobs, "run_once", lambda db, wid, lane=None: "done")
    monkeypatch.setattr(worker, "start_long_lane", lambda wid: _Ev())
    monkeypatch.setattr(worker, "start_fill_lanes", lambda wid: [])     # #2106 补全道线程另测（test_job_lanes）
    monkeypatch.setattr(worker, "start_bulk_lanes", lambda wid: [])   # #2110 批量道线程另测（test_jobs_2110）
    monkeypatch.setattr(worker, "start_heartbeat", lambda r, wid, interval=0: _Ev())
    monkeypatch.setattr(worker, "STARTUP_GRACE_SECONDS", 0)
    monkeypatch.setattr(worker.get_settings(), "kb_ingest_scan_seconds", 900)
    now = [1000.0]
    monkeypatch.setattr(worker.time, "monotonic", lambda: now[0])
    rounds = [0]

    def _run_once(db, wid, lane=None) -> str:  # noqa: ARG001
        rounds[0] += 1
        now[0] += 300                                     # 每轮过 5 分钟
        if rounds[0] >= 7:
            worker._stop = True
        return "done"

    monkeypatch.setattr(worker.jobs, "run_once", _run_once)
    monkeypatch.setattr(worker, "_stop", False)
    worker.main()
    assert calls == ["ingest"] * 3                        # 35 分钟内：0、15、30 分钟各一次


class _Ev:
    def set(self) -> None:
        pass

    def join(self, timeout: float | None = None) -> None:
        pass


def _bash() -> str:
    bash = shutil.which("bash")
    if not bash or os.name == "nt":
        pytest.skip("需要 Linux bash（CI 上跑）")
    return bash


def _block(path: Path, name: str) -> str:
    text = path.read_text(encoding="utf-8")
    return text[text.index(f"# >>> {name}"):text.index(f"# <<< {name}")]


def _wait_worker(tmp_path: Path, worker_state: str) -> tuple[int, str]:
    bash = _bash()
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "curl").write_text(
        "#!/bin/sh\nprintf '%s' '{\"status\": \"ok\", \"checks\": {\"worker\": \"" + worker_state + "\"}}'\n")
    (stub / "curl").chmod(0o755)
    script = _block(SCRIPTS / "pr_test.sh", "wait_healthy") + f'\nHEALTH_STEP=1 wait_worker http://x 2 "{tmp_path}"\n'
    env = {**os.environ, "PATH": f"{stub}:{os.environ['PATH']}"}
    rc = subprocess.run([bash, "-c", script], env=env, check=False).returncode
    return rc, (tmp_path / "worker.log").read_text(encoding="utf-8")


def test_wait_worker_ok(tmp_path: Path) -> None:
    rc, log = _wait_worker(tmp_path, "ok")
    assert rc == 0 and "worker=ok" in log


def test_wait_worker_times_out_when_down(tmp_path: Path) -> None:
    rc, log = _wait_worker(tmp_path, "down: 没有在线的 worker")
    assert rc == 1 and "worker=down" in log


def test_runner_scripts_wait_worker_before_smoke() -> None:
    pr = (SCRIPTS / "pr_test.sh").read_text(encoding="utf-8")
    assert pr.index("wait_worker \"$BASE\"") < pr.index("bash scripts/smoke_test.sh")
    assert "env_fail" in pr[pr.index("wait_worker \"$BASE\""):pr.index("bash scripts/smoke_test.sh")]
    nightly = (SCRIPTS / "nightly_main_regression.sh").read_text(encoding="utf-8")
    assert nightly.index("wait_worker \"$BASE\"") < nightly.index("bash scripts/smoke_test.sh")


def test_smoke_intake_poll_widened() -> None:
    smoke = (SCRIPTS / "smoke_test.sh").read_text(encoding="utf-8")
    assert "for i in $(seq 1 60); do   # 等 worker 解析并去标识，最多 180 秒" in smoke
    assert "deid_pending|deid_passed) break;; esac; sleep 3" in smoke


def test_nightly_mock_llm_overrides_real_model(tmp_path: Path) -> None:
    bash = _bash()
    env_file = tmp_path / ".env"
    env_file.write_text("A=1\nLLM_BASE_URL=https://api.example.invalid\nLLM_API_KEY=sk-real\nLLM_EXTERNAL=true\n"
                        "LLM_MODEL_CATALOG=/x.yaml\n", encoding="utf-8")
    fn = _block(SCRIPTS / "nightly_main_regression.sh", "mock_llm_env")
    for profiles, mocked in (("mock-llm", True), ("monitoring,mock-llm", True), ("", False)):
        env_file.write_text(env_file.read_text(encoding="utf-8"), encoding="utf-8")
        before = env_file.read_text(encoding="utf-8")
        subprocess.run([bash, "-c", fn + f'\nmock_llm_env "{env_file}"\n'], check=True,
                       env={**os.environ, "COMPOSE_PROFILES": profiles})
        text = env_file.read_text(encoding="utf-8")
        if mocked:
            assert "LLM_BASE_URL=http://mock-llm:8000/v1" in text and "api.example.invalid" not in text
            assert "sk-real" not in text and "LLM_EXTERNAL=false" in text and "LLM_MODEL_CATALOG=\n" in text
            assert text.startswith("A=1\n")
        else:
            assert text == before


def test_nightly_restores_real_env_after_mock(tmp_path: Path) -> None:
    bash = _bash()
    env_file = tmp_path / ".env"
    env_file.write_text("LLM_BASE_URL=https://api.example.invalid\nLLM_API_KEY=sk-real\n", encoding="utf-8")
    fn = _block(SCRIPTS / "nightly_main_regression.sh", "mock_llm_env")
    subprocess.run([bash, "-c", fn + f'\nmock_llm_env "{env_file}"\n'], check=True,
                   env={**os.environ, "COMPOSE_PROFILES": "mock-llm"})
    assert "sk-real" in (tmp_path / ".env.real").read_text(encoding="utf-8")
    nightly = (SCRIPTS / "nightly_main_regression.sh").read_text(encoding="utf-8")
    assert 'mv -f "$REPO/.env.real" "$REPO/.env"' in nightly
