"""#2262：试用机断网暂存、恢复后只补发一条汇总（scripts/trial_report_send.sh）。

出口探测用 file:// 地址模拟：HTML 认证页 = 被拦，JSON = 通畅；发送命令换成追加到文件的桩。
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "trial_report_send.sh"
BASH = shutil.which("bash") or "bash"
pytestmark = pytest.mark.skipif(
    not all(shutil.which(c) for c in ("bash", "curl", "flock", "awk", "sed")),
    reason="需要 bash、curl、flock、awk、sed")


def _env(tmp: Path, probe: Path) -> dict[str, str]:
    import os
    sent = tmp / "sent.txt"
    return {**os.environ, "TRIAL_QUEUE_DIR": str(tmp / "q"), "TRIAL_PROBE_URL": probe.as_uri(),
            "TRIAL_PROBE_EXPECT": '"current_user_url"', "TRIAL_PROBE_SEC": "5",
            "TRIAL_SEND_CMD": f"cat >> {sent.as_posix()}; echo ==== >> {sent.as_posix()}"}


def _run(env: dict[str, str], key: str, msg: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([BASH, str(SCRIPT), key, msg], env=env, capture_output=True, text=True, timeout=60)


def test_blocked_queues_then_recovers_with_one_summary(tmp_path: Path) -> None:
    probe = tmp_path / "probe.txt"
    probe.write_text("<html><body>请登录酒店 Wi-Fi 认证</body></html>", encoding="utf-8")
    env = _env(tmp_path, probe)
    sent = tmp_path / "sent.txt"
    assert _run(env, "#100", "第一版结论").returncode == 0
    assert _run(env, "#100", "最新结论").returncode == 0
    assert _run(env, "#200", "另一单").returncode == 0
    assert not sent.exists()  # 被拦：一条都没发
    queue = (tmp_path / "q" / "queue.tsv").read_text(encoding="utf-8").splitlines()
    assert len(queue) == 3
    # 恢复
    probe.write_text('{"current_user_url": "https://api.github.com/user"}', encoding="utf-8")
    assert _run(env, "#300", "恢复后的新回报").returncode == 0
    text = sent.read_text(encoding="utf-8")
    assert text.count("====") == 1  # 只发一条
    assert "最新结论" in text and "第一版结论" not in text  # 每单取最新
    assert "另一单" in text and "恢复后的新回报" in text
    assert (tmp_path / "q" / "queue.tsv").read_text(encoding="utf-8") == ""


def test_second_instance_exits_on_lock(tmp_path: Path) -> None:
    probe = tmp_path / "probe.txt"
    probe.write_text('{"current_user_url": "x"}', encoding="utf-8")
    env = _env(tmp_path, probe)
    (tmp_path / "q").mkdir()
    holder = subprocess.Popen([BASH, "-c", f"exec 9>{(tmp_path / 'q' / '.send.lock').as_posix()}; flock -n 9; sleep 8"])
    try:
        import time
        time.sleep(1)
        r = _run(env, "#100", "并发的一份")
        assert r.returncode == 0
        assert not (tmp_path / "sent.txt").exists()  # 因锁退出，没发
        assert "并发的一份" in (tmp_path / "q" / "queue.tsv").read_text(encoding="utf-8")
        assert "another sender" in (tmp_path / "q" / "trial_report_send.log").read_text(encoding="utf-8")
    finally:
        holder.kill()


MULTI = "第一行\n第二行\t带TAB\n字面"


def test_multiline_and_tab_message_keeps_queue_lines_intact(tmp_path: Path) -> None:
    probe = tmp_path / "probe.txt"
    probe.write_text("<html>认证页</html>", encoding="utf-8")
    env = _env(tmp_path, probe)
    sent = tmp_path / "sent.txt"
    assert _run(env, "#100", MULTI).returncode == 0
    assert _run(env, "#200", "单行").returncode == 0
    queue = (tmp_path / "q" / "queue.tsv").read_text(encoding="utf-8").splitlines()
    assert len(queue) == 2 and all(len(row.split("\t")) == 3 for row in queue)
    probe.write_text('{"current_user_url": "x"}', encoding="utf-8")
    assert _run(env, "#300", "恢复").returncode == 0
    text = sent.read_text(encoding="utf-8")
    assert "队列 3 条" in text
    assert "- #100：" in text and MULTI in text
