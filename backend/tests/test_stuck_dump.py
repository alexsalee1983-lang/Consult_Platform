"""#2142 A/B：卡住的任务能自己说出卡在哪一行。

A：worker 启动时登记 SIGUSR1 → 所有线程调用栈打到 stderr（docker compose logs 可见），只含文件名、行号、函数名，不含业务内容。
B：任务道里一次执行超过 JOB_STUCK_DUMP_SECONDS 秒，看门狗自动转储一次所有线程调用栈，并记一条 WARNING（道名、任务编号、种类、已运行秒数）。
"""
from __future__ import annotations

import logging
import threading
import time

from app.services import stuck_dump


def test_track_marks_busy_and_clears():
    w = stuck_dump.Watchdog(threshold=60)
    with w.track("short", "w1"):
        assert w.busy()["w1"][0] == "short"
    assert w.busy() == {}


def test_watchdog_dumps_once_when_lane_stuck(tmp_path, caplog):
    out = tmp_path / "dump.txt"
    w = stuck_dump.Watchdog(threshold=0.2, dump_path=str(out), job_lookup=lambda wid: [(31803, "kb.source_fill_backfill")])
    release = threading.Event()

    def _stuck() -> None:
        with w.track("short", "w1"):
            release.wait(5)

    t = threading.Thread(target=_stuck, name="lane-short-test")
    t.start()
    time.sleep(0.4)
    with caplog.at_level(logging.WARNING, logger="worker.stuck"):
        assert w.check() == ["short"]
        assert w.check() == []          # 同一次执行只转储一次
    release.set()
    t.join(5)
    text = out.read_text(encoding="utf-8", errors="replace")
    assert "lane-short-test" in text or "_stuck" in text   # 调用栈里能看到卡住的线程/函数
    assert "31803" in caplog.text and "kb.source_fill_backfill" in caplog.text


def test_parallel_threads_same_lane_tracked_separately():
    # 补全道多个线程共用道名 fill，按 worker 编号分开记，互不覆盖
    w = stuck_dump.Watchdog(threshold=60)
    with w.track("fill", "w-fill0"), w.track("fill", "w-fill1"):
        assert set(w.busy()) == {"w-fill0", "w-fill1"}


def test_watchdog_quiet_when_fast():
    w = stuck_dump.Watchdog(threshold=60)
    with w.track("short", "w1"):
        assert w.check() == []


def test_threshold_zero_disables(monkeypatch):
    monkeypatch.setenv("JOB_STUCK_DUMP_SECONDS", "0")
    assert stuck_dump.threshold_from_env() == 0
    w = stuck_dump.Watchdog(threshold=0)
    with w.track("short", "w1"):
        time.sleep(0.01)
        assert w.check() == []


def test_register_signal_is_safe():
    # Windows 没有 SIGUSR1：返回 False 不报错；Linux 上登记成功返回 True
    assert stuck_dump.register_signal_dump() in (True, False)
