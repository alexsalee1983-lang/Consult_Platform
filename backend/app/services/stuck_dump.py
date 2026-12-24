"""卡住任务的现场转储（#2142 A/B，只用标准库 faulthandler）。

A：worker 启动时登记 SIGUSR1。任务卡住时在部署机执行
   `docker compose kill -s SIGUSR1 worker`，所有线程当前调用栈立即打到 worker 日志（stderr），进程照常运行。
B：看门狗：任务道里一次执行超过 JOB_STUCK_DUMP_SECONDS 秒（默认 600，0 关闭），自动转储一次所有线程调用栈，
   并记一条 WARNING（道名、任务编号、种类、已运行秒数）。转储同时追加到 WORKER_STUCK_DUMP_FILE（默认 /tmp/worker-stuck.txt）。

调用栈只含文件名、行号、函数名和线程名，不含任务内容或客户原文（红线 4）。
"""
from __future__ import annotations

import faulthandler
import logging
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager

log = logging.getLogger("worker.stuck")

DEFAULT_THRESHOLD = 600
DEFAULT_DUMP_FILE = "/tmp/worker-stuck.txt"  # nosec B108  容器内诊断文件，只含调用栈

JobLookup = Callable[[str], list[tuple[int, str]]]


def threshold_from_env() -> float:
    try:
        return max(0.0, float(os.environ.get("JOB_STUCK_DUMP_SECONDS", DEFAULT_THRESHOLD)))
    except ValueError:
        return float(DEFAULT_THRESHOLD)


def _thread_names() -> str:
    return "\n".join(f"线程 0x{t.ident or 0:016x} = {t.name}" for t in threading.enumerate())


def dump_all(reason: str, path: str | None = None) -> None:
    """把所有线程调用栈打到 stderr，path 给出时再追加一份到文件。"""
    header = f"=== 线程转储 {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} 原因：{reason}\n{_thread_names()}\n"
    targets = [sys.stderr]
    fh = None
    if path:
        try:
            fh = open(path, "a", encoding="utf-8")  # noqa: SIM115  faulthandler 需要真实文件描述符
            targets.append(fh)
        except OSError as e:
            log.warning("转储文件打不开：%s", type(e).__name__)
    try:
        for f in targets:
            try:
                f.write(header)
                f.flush()
                faulthandler.dump_traceback(file=f, all_threads=True)
                f.flush()
            except (OSError, ValueError, AttributeError) as e:  # 测试环境 stderr 可能没有 fileno
                log.warning("线程转储写出失败：%s", type(e).__name__)
    finally:
        if fh is not None:
            fh.close()


def register_signal_dump() -> bool:
    """A：登记 SIGUSR1 → 所有线程调用栈打到 stderr。没有 SIGUSR1 的平台（Windows）返回 False。"""
    sig = getattr(signal, "SIGUSR1", None)
    if sig is None:
        return False
    try:
        faulthandler.register(sig, file=sys.stderr, all_threads=True, chain=False)
    except (OSError, ValueError, AttributeError, RuntimeError) as e:
        log.warning("SIGUSR1 线程转储登记失败：%s", type(e).__name__)
        return False
    return True


def _db_lookup(wid: str) -> list[tuple[int, str]]:
    from sqlalchemy import select

    from ..core.db import SessionLocal
    from ..models.job import Job

    with SessionLocal() as db:
        rows = db.execute(select(Job.id, Job.kind).where(Job.worker == wid, Job.status == "running")).all()
    return [(int(i), str(k)) for i, k in rows]


class Watchdog:
    """B：记录每条道当前这次执行的开始时间；check() 发现超过阈值就转储一次。"""

    def __init__(self, threshold: float | None = None, dump_path: str | None = None,
                 job_lookup: JobLookup | None = None) -> None:
        self.threshold = threshold_from_env() if threshold is None else threshold
        self.dump_path = dump_path if dump_path is not None else os.environ.get("WORKER_STUCK_DUMP_FILE", DEFAULT_DUMP_FILE)
        self.job_lookup = job_lookup or _db_lookup
        self._lock = threading.Lock()
        self._busy: dict[str, tuple[str, float, int]] = {}   # worker 编号（每条道线程唯一）→ (道名, 开始时刻, 执行序号)
        self._dumped: set[tuple[str, int]] = set()
        self._seq = 0

    @contextmanager
    def track(self, lane: str, wid: str) -> Generator[None]:
        with self._lock:
            self._seq += 1
            seq = self._seq
            self._busy[wid] = (lane, time.monotonic(), seq)
        try:
            yield
        finally:
            with self._lock:
                self._busy.pop(wid, None)
                self._dumped.discard((wid, seq))   # 执行结束即清，集合不随卡住次数增长

    def busy(self) -> dict[str, tuple[str, float, int]]:
        with self._lock:
            return dict(self._busy)

    def check(self) -> list[str]:
        """返回本次新转储的道名。"""
        if self.threshold <= 0:
            return []
        now = time.monotonic()
        hit: list[tuple[str, str, float]] = []
        with self._lock:
            for wid, (lane, started, seq) in self._busy.items():
                if now - started >= self.threshold and (wid, seq) not in self._dumped:
                    self._dumped.add((wid, seq))
                    hit.append((lane, wid, now - started))
        for lane, wid, secs in hit:
            try:
                jobs_desc = ", ".join(f"{i}/{k}" for i, k in self.job_lookup(wid)) or "无"
            except Exception as e:  # noqa: BLE001  数据库不可用也要转储
                jobs_desc = f"查不到（{type(e).__name__}）"
            log.warning("任务道 %s（%s）一次执行已 %d 秒未结束，疑似卡住；任务：%s；已转储线程调用栈",
                        lane, wid, int(secs), jobs_desc)
            dump_all(f"道 {lane} 执行 {int(secs)} 秒未结束；任务 {jobs_desc}", self.dump_path)
        return [h[0] for h in hit]

    def start(self, interval: float = 30.0) -> threading.Event:
        stop = threading.Event()

        def _loop() -> None:
            while not stop.wait(interval):
                try:
                    self.check()
                except Exception as e:  # noqa: BLE001  看门狗自身出错不影响任务
                    log.warning("卡住看门狗出错：%s", type(e).__name__)

        threading.Thread(target=_loop, name="worker-stuck-watchdog", daemon=True).start()
        return stop
