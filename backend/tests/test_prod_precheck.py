"""生产配套只读检查脚本 scripts/prod_precheck.sh（#2600）：.env 三项判定与输出格式。"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "prod_precheck.sh"


def _run(tmp_path: Path, body: str) -> tuple[int, dict[str, str], str]:
    bash = os.environ.get("GOLIVE_BASH") or shutil.which("bash")
    if not bash or (os.name == "nt" and not os.environ.get("GOLIVE_BASH")):
        pytest.skip("需要 bash")
    env = tmp_path / "env"
    env.write_text(body, encoding="utf-8", newline="\n")
    r = subprocess.run([bash, str(SCRIPT), "--env-file", env.as_posix(),
                        "--backup-dir", (tmp_path / "none").as_posix()],
                       capture_output=True, text=True, encoding="utf-8", check=False)
    rows = {p[0]: p[1] for p in (ln.split() for ln in r.stdout.splitlines()) if len(p) >= 2}
    return r.returncode, rows, r.stdout


def test_env_items_ok(tmp_path: Path) -> None:
    rc, rows, out = _run(tmp_path, "LLM_EXTERNAL=false\nCOOKIE_SECURE=true\nKB_CANDIDATE_DAYS=0\nSECRET=abc123xyz\n")
    assert rows["LLM_EXTERNAL"] == rows["COOKIE_SECURE"] == rows["KB_CANDIDATE_DAYS"] == "ok"
    assert "abc123xyz" not in out
    assert all(v in ("ok", "no") for v in rows.values())
    assert rc == sum(v == "no" for v in rows.values())
    assert rows["密钥离线"] == "no"


def test_env_items_no(tmp_path: Path) -> None:
    _, rows, _ = _run(tmp_path, "LLM_EXTERNAL=true\nCOOKIE_SECURE=false\nKB_CANDIDATE_DAYS=7\n")
    assert [rows[k] for k in ("LLM_EXTERNAL", "COOKIE_SECURE", "KB_CANDIDATE_DAYS")] == ["no"] * 3


def test_read_only_script() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    assert not re.search(r"\b(rm|mv|chmod|chown|sed -i|systemctl (start|stop|enable)|>>)\b", text)
