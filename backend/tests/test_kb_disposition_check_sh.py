"""#2598 N2/N12：部署机 scripts/kb_disposition_check.sh 的推负责人与发群。

compose 命令换成桩脚本（KB_DISPOSITION_DC），只断言去重记录和推送命令的调用；不连容器、不联网。
环境 K 的 env 示例须写明这条 cron 与推送命令（#2598：K 上没配，须人担责 171 条 24 小时推负责人 0 条）。
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "kb_disposition_check.sh"
BASH = shutil.which("bash") or "bash"
needs_bash = pytest.mark.skipif(not shutil.which("bash"), reason="需要 bash")


def _run(tmp: Path, owner_out: str, owner_rc: int, check_out: str = "知识在审去向停滞：Agent 补全", check_rc: int = 1):
    fake = tmp / "dc.sh"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        'case "${@: -1}" in\n'
        f"  kb-disposition-owner) printf '%s' '{owner_out}'; exit {owner_rc};;\n"
        f"  kb-disposition-check) printf '%s\\n' '{check_out}'; exit {check_rc};;\n"
        "esac\nexit 9\n", encoding="utf-8")
    rec = tmp / "sent.txt"
    send = tmp / "send.sh"
    send.write_text(f'#!/usr/bin/env bash\nprintf "%s\\n---\\n" "$1" >> "{rec.as_posix()}"\n', encoding="utf-8")
    stamp = tmp / "stamp"
    env = {**os.environ, "KB_DISPOSITION_DC": f"bash {fake.as_posix()}", "KB_DISPOSITION_OWNER_HOUR": "0",
           "KB_DISPOSITION_STAMP": stamp.as_posix(), "KB_DISPOSITION_ALERT_CMD": f"bash {send.as_posix()}"}
    env.pop("KB_DISPOSITION_OWNER_CMD", None)
    p = subprocess.run([BASH, SCRIPT.as_posix()], capture_output=True, text=True, encoding="utf-8", env=env)
    assert p.returncode == 0, p.stderr
    return (stamp.read_text(encoding="utf-8") if stamp.exists() else ""), \
        (rec.read_text(encoding="utf-8") if rec.exists() else "")


@needs_bash
def test_owner_digest_pushed_once_a_day(tmp_path):
    stamp, sent = _run(tmp_path, "知识人工卡须人担责 3 条，今日推最老 3 条请定：", 1)
    assert stamp.count(" owner") == 1 and "知识人工卡须人担责 3 条" in sent
    assert "知识在审去向停滞" in sent                                          # 告警照常发群


@needs_bash
def test_owner_command_crash_not_marked_pushed(tmp_path):
    """后端报错退出码也是 1、标准输出为空：不能当成已推（此前记了当天已推，整天不再推）。"""
    stamp, sent = _run(tmp_path, "", 1)
    assert " owner" not in stamp
    assert "须人担责" not in sent


def test_env_k_example_documents_disposition_cron():
    text = (REPO / "deploy" / "kb-host" / "env.kb-host.example").read_text(encoding="utf-8")
    assert "scripts/kb_disposition_check.sh" in text
    for key in ("KB_DISPOSITION_ALERT_CMD", "KB_DISPOSITION_OWNER_CMD"):
        assert key in text, key
