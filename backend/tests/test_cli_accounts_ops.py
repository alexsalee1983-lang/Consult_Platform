"""六期 A196：app/cli 拆包后账号与运维子命令的行为测试（口令交互用补丁代替）。"""
from __future__ import annotations

import itertools
import uuid

from sqlalchemy import select

from app import cli
from app.cli import accounts
from app.core import secretbox
from app.core.db import SessionLocal
from app.models import User

GOOD = "Abcdef!23456xyz"


def _name() -> str:
    return f"cli-{uuid.uuid4().hex[:8]}"


def _answers(monkeypatch, *seq: str) -> None:
    it = itertools.chain(seq)
    monkeypatch.setattr(accounts.getpass, "getpass", lambda prompt="": next(it))


def test_create_user_retries_weak_and_mismatch_then_creates(monkeypatch, capsys):
    name = _name()
    _answers(monkeypatch, "short", GOOD, "different", GOOD, GOOD)
    assert cli.main(["create-user", "--username", name, "--display-name", "测试顾问"]) == 0
    out = capsys.readouterr().out
    assert "两次输入不一致" in out and f"已创建用户 {name}" in out and "密钥：" in out
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        assert u is not None and u.display_name == "测试顾问"
    assert cli.main(["create-user", "--username", name]) == 1
    assert "已存在" in capsys.readouterr().err


def test_unlock_and_reset_totp(monkeypatch, capsys):
    name = _name()
    _answers(monkeypatch, GOOD, GOOD)
    assert cli.main(["create-user", "--username", name]) == 0
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        u.failed_logins = 5
        db.commit()
        old_secret = u.totp_secret
    assert cli.main(["unlock", "--username", name]) == 0
    assert cli.main(["reset-totp", "--username", name]) == 0
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        assert u.failed_logins == 0 and u.locked_until is None
        assert u.totp_secret != old_secret and u.totp_last_step == 0
    capsys.readouterr()
    assert cli.main(["unlock", "--username", "no-such-user"]) == 1
    assert cli.main(["reset-totp", "--username", "no-such-user"]) == 1
    assert "不存在" in capsys.readouterr().err


def test_totp_rekey_without_keys(monkeypatch, capsys):
    monkeypatch.setattr(secretbox, "keys", lambda: [])
    assert cli.main(["totp-rekey"]) == 1
    assert "TOTP_KEYS" in capsys.readouterr().err


def test_totp_rekey_with_key(monkeypatch, capsys):
    if not secretbox.keys():
        monkeypatch.setattr(secretbox, "keys", lambda: [("k-test", b"0" * 32)])
        monkeypatch.setattr(secretbox, "needs_rekey", lambda enc: False)
    assert cli.main(["totp-rekey"]) == 0
    assert "重新加密" in capsys.readouterr().out


def test_jobs_status_lists_failed(capsys):
    from app.models import Job
    from app.services import jobs

    with SessionLocal() as db:
        job_id = jobs.enqueue(db, "system.selfcheck", created_by="cli", max_attempts=1)
        job = db.get(Job, job_id)
        job.status = "failed"
        job.last_error = "测试失败"
        db.commit()
    assert cli.main(["jobs"]) == 0
    out = capsys.readouterr().out
    assert "后台任务" in out and f"失败 #{job_id}" in out


def test_selfcheck_times_out_without_worker(capsys):
    assert cli.main(["selfcheck", "--wait", "0"]) == 3
    assert "超时" in capsys.readouterr().err


def test_selfcheck_reports_done(monkeypatch, capsys):
    from app.models import Job
    from app.services import jobs

    real = jobs.enqueue

    def enqueue_done(db, *a, **kw):
        job_id = real(db, *a, **kw)
        db.get(Job, job_id).status = "done"
        db.commit()
        return job_id

    monkeypatch.setattr(jobs, "enqueue", enqueue_done)
    assert cli.main(["selfcheck", "--wait", "5"]) == 0
    assert "done" in capsys.readouterr().out


def test_kb_reembed_reports_nothing_or_count(monkeypatch, capsys):
    from app.kb import search

    monkeypatch.setattr(search, "reembed_all", lambda db, created_by: 0)
    assert cli.main(["kb-reembed"]) == 1
    monkeypatch.setattr(search, "reembed_all", lambda db, created_by: 3)
    assert cli.main(["kb-reembed"]) == 0
    assert "3 个已发布版本" in capsys.readouterr().out
