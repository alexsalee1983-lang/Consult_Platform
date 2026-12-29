"""备份加密方式 scripts/backup_crypto.sh：公钥收件人与对称口令两种模式（#2387）。

脚本级测试：临时 GNUPGHOME 里生成虚拟收件人密钥，source 脚本调用 enc_setup / enc / dec_setup / dec。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CRYPTO = REPO / "scripts" / "backup_crypto.sh"
BACKUP = REPO / "scripts" / "backup.sh"
UID = "BANK-A 备份测试 <backup@bank-a.invalid>"


def _bash() -> str:
    bash = os.environ.get("GOLIVE_BASH") or shutil.which("bash")
    if not bash or (os.name == "nt" and not os.environ.get("GOLIVE_BASH")):
        pytest.skip("需要 bash（CI 上跑；Windows 设 GOLIVE_BASH 指向 Git Bash）")
    return bash


def _posix(p: Path) -> str:
    s = p.as_posix()
    if os.name == "nt" and len(s) > 1 and s[1] == ":":   # Git Bash 路径
        s = f"/{s[0].lower()}{s[2:]}"
    return s


def _sh(home: Path, script: str, **env: str) -> subprocess.CompletedProcess[str]:
    full = {**os.environ, "GNUPGHOME": _posix(home), **env}
    body = f'set -euo pipefail\ndie() {{ echo "失败：$*" >&2; exit 2; }}\n. "{_posix(CRYPTO)}"\n{script}'
    return subprocess.run([_bash(), "-c", body], capture_output=True, text=True,
                          encoding="utf-8", env=full, check=False)


def _gen(home: Path, expire: str, faked: str = "") -> str:
    """生成无口令的虚拟收件人密钥（ed25519 + cv25519 加密子钥），返回主密钥指纹。"""
    fake = f"--faked-system-time {faked}! " if faked else ""
    r = _sh(home, f"gpg --batch --quiet {fake}--pinentry-mode loopback --passphrase '' "
                  f"--quick-gen-key '{UID}' future-default default {expire} 2>/dev/null")
    assert r.returncode == 0, r.stderr
    fprs = _sh(home, "gpg --batch --with-colons --fixed-list-mode --list-keys | "
                     "awk -F: '$1==\"pub\"{p=1;next} p&&$1==\"fpr\"{print $10;p=0}'").stdout.split()
    return fprs[-1]


def _sub_fpr(home: Path, fpr: str) -> str:
    out = _sh(home, f"gpg --batch --with-colons --fixed-list-mode --list-keys {fpr}").stdout
    return [ln.split(":")[9] for ln in out.splitlines() if ln.startswith("fpr:")][1]


@pytest.fixture()
def home() -> Iterator[Path]:
    if not shutil.which("gpg") and not os.environ.get("GOLIVE_BASH"):
        pytest.skip("需要 gpg")
    h = Path(tempfile.mkdtemp(prefix="gpg"))   # 短路径：gpg-agent 套接字路径有长度上限
    os.chmod(h, 0o700)
    yield h
    _sh(h, "gpgconf --kill gpg-agent 2>/dev/null || true")
    shutil.rmtree(h, ignore_errors=True)


ROUNDTRIP = """
enc_setup
printf 'BANK-A 虚拟备份内容' | enc "$OUT/x.gpg"
enc_manifest > "$OUT/m.json"
dec_setup "$MODE" "$RCPT"
dec "$OUT/x.gpg" "$OUT/x"
cat "$OUT/x"
"""


def test_pubkey_roundtrip_and_manifest(home: Path, tmp_path: Path) -> None:
    fpr = _gen(home, "1y")
    spaced = " ".join(fpr[i:i + 4] for i in range(0, 40, 4)).lower()   # 带空格小写也认
    r = _sh(home, ROUNDTRIP, BACKUP_GPG_RECIPIENT=spaced, OUT=_posix(tmp_path), MODE="pubkey", RCPT=fpr,
            BACKUP_PASSPHRASE_FILE="")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "BANK-A 虚拟备份内容"
    assert "告警" not in r.stderr
    assert json.loads((tmp_path / "m.json").read_text(encoding="utf-8")) == {"mode": "pubkey", "recipient": fpr}
    # 密文确实是给公钥的（不是对称包）
    pk = _sh(home, f'gpg --batch --list-packets "{_posix(tmp_path / "x.gpg")}" 2>/dev/null').stdout
    assert ":pubkey enc packet:" in pk


def test_symmetric_unchanged(home: Path, tmp_path: Path) -> None:
    pf = tmp_path / "bk.pass"
    pf.write_text("x" * 32, encoding="utf-8")
    os.chmod(pf, 0o600)
    if os.name == "nt":
        pytest.skip("NTFS 上 chmod 600 不生效，口令文件权限检查在 CI 上覆盖")
    r = _sh(home, ROUNDTRIP, BACKUP_PASSPHRASE_FILE=_posix(pf), OUT=_posix(tmp_path), MODE="", RCPT="")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "BANK-A 虚拟备份内容"
    assert json.loads((tmp_path / "m.json").read_text(encoding="utf-8")) == {"mode": "symmetric"}
    pk = _sh(home, f'gpg --batch --list-packets --pinentry-mode loopback --passphrase-file "{_posix(pf)}" '
                   f'"{_posix(tmp_path / "x.gpg")}" 2>/dev/null').stdout
    assert ":symkey enc packet:" in pk


def test_symmetric_requires_passphrase_or_recipient(home: Path) -> None:
    r = _sh(home, "enc_setup", BACKUP_PASSPHRASE_FILE="", BACKUP_GPG_RECIPIENT="")
    assert r.returncode == 2
    assert "BACKUP_GPG_RECIPIENT" in r.stderr and "BACKUP_PASSPHRASE_FILE" in r.stderr


def test_near_expiry_warns(home: Path) -> None:
    fpr = _gen(home, "5d")
    r = _sh(home, "enc_setup", BACKUP_GPG_RECIPIENT=fpr)
    assert r.returncode == 0, r.stderr
    assert "备份告警" in r.stderr and "天过期" in r.stderr


def test_expired_key_fails(home: Path) -> None:
    fpr = _gen(home, "1y", faked="20200101T000000")
    r = _sh(home, "enc_setup", BACKUP_GPG_RECIPIENT=fpr)
    assert r.returncode == 2
    assert "过期" in r.stderr


def test_fingerprint_mismatch_fails(home: Path) -> None:
    fpr = _gen(home, "1y")
    other = ("0" if fpr[0] != "0" else "1") + fpr[1:]
    r = _sh(home, "enc_setup", BACKUP_GPG_RECIPIENT=other)
    assert r.returncode == 2 and "没有收件人公钥" in r.stderr
    r = _sh(home, "enc_setup", BACKUP_GPG_RECIPIENT=_sub_fpr(home, fpr))   # 子钥指纹不算主密钥指纹
    assert r.returncode == 2 and "不一致" in r.stderr
    r = _sh(home, "enc_setup", BACKUP_GPG_RECIPIENT="backup@bank-a.invalid")   # 不接受邮箱或短 ID
    assert r.returncode == 2 and "完整指纹" in r.stderr


def test_restore_without_secret_key_fails(home: Path) -> None:
    fpr = _gen(home, "1y")
    _sh(home, f"gpg --batch --yes --pinentry-mode loopback --delete-secret-keys {fpr}")
    r = _sh(home, f'dec_setup pubkey {fpr}')
    assert r.returncode == 2 and "私钥" in r.stderr
    r = _sh(home, "dec_setup bogus x")
    assert r.returncode == 2 and "不认识" in r.stderr


def test_backup_sh_checks_before_touching_docker(home: Path, tmp_path: Path) -> None:
    """backup.sh 在动数据库之前就核对公钥：指纹不符直接退出码 2。"""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "docker"
    fake.write_text("#!/bin/sh\necho docker-called >> \"$DOCKER_LOG\"\nexit 1\n", encoding="utf-8", newline="\n")
    fake.chmod(0o755)
    log = tmp_path / "docker.log"
    r = _sh(home, f'PATH="{_posix(bindir)}:$PATH" bash "{_posix(BACKUP)}" "{_posix(tmp_path / "bk")}"',
            BACKUP_GPG_RECIPIENT="A" * 40, DOCKER_LOG=_posix(log))
    assert r.returncode == 2, r.stderr
    assert "备份失败" in r.stderr and "没有收件人公钥" in r.stderr
    # 只有 db_names.sh 读 compose 配置那一次，没有 exec/pg_dump
    assert log.read_text(encoding="utf-8").count("docker-called") <= 1 if log.exists() else True
    assert not (tmp_path / "bk").exists()
