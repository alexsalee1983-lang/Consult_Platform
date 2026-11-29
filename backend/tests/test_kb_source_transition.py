"""四期 A48：kb-source-transition 命令行以指定的真实知识管理员账号流转来源状态，只调 source_registry.transition()。"""
import secrets

from sqlalchemy import select

from app.cli import main as cli_main
from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT
from app.kb import source_registry as sr
from app.models import AuditLog, KbSource, KbSourceEvent, User

from .conftest import create_user


def _make(expert: str, status: str = "trial") -> str:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == expert))
        src = sr.create(db, user, name="转正测试来源", url=f"https://a48-{secrets.token_hex(4)}.example.org/",
                        license="公开发布，可内部引用并注明出处", authority_kind="白皮书")
        if status == "trial":
            sr.transition(db, user, src.code, "trial")
        return src.code


def _status(code: str) -> str:
    with SessionLocal() as db:
        return db.scalar(select(KbSource.status).where(KbSource.code == code))


def test_admin_approves_trial_to_active_with_audit(capsys):
    expert = create_user((KNOWLEDGE_EXPERT,))[0]
    admin = create_user((KNOWLEDGE_ADMIN,))[0]
    code = _make(expert)
    assert cli_main(["kb-source-transition", "--code", code, "--to", "active", "--by", admin]) == 0
    with SessionLocal() as db:
        src = db.scalar(select(KbSource).where(KbSource.code == code))
        assert src.status == "active" and src.approved_by == admin
        ev = db.scalars(select(KbSourceEvent).where(KbSourceEvent.source_id == src.id)
                        .order_by(KbSourceEvent.id)).all()[-1]
        assert ev.actor == admin and ev.to_status == "active"
        log = db.scalars(select(AuditLog).where(AuditLog.action == "kb.source.status")
                         .order_by(AuditLog.id.desc())).first()
        assert log.actor == admin
    assert "成功 1" in capsys.readouterr().out


def test_non_admin_unknown_and_system_accounts_rejected():
    expert = create_user((KNOWLEDGE_EXPERT,))[0]
    code = _make(expert)
    assert cli_main(["kb-source-transition", "--code", code, "--to", "active", "--by", expert]) == 1
    assert cli_main(["kb-source-transition", "--code", code, "--to", "active", "--by", "no-such-user"]) == 1
    assert cli_main(["kb-source-transition", "--code", code, "--to", "active", "--by", sr.AUTO_ACTOR]) == 1
    sysadmin = create_user((KNOWLEDGE_ADMIN,), username="platform:" + secrets.token_hex(3))[0]
    assert cli_main(["kb-source-transition", "--code", code, "--to", "active", "--by", sysadmin]) == 1
    assert _status(code) == "trial"


def test_disabled_admin_rejected():
    expert = create_user((KNOWLEDGE_EXPERT,))[0]
    admin = create_user((KNOWLEDGE_ADMIN,))[0]
    with SessionLocal() as db:
        db.scalar(select(User).where(User.username == admin)).is_active = False
        db.commit()
    code = _make(expert)
    assert cli_main(["kb-source-transition", "--code", code, "--to", "active", "--by", admin]) == 1
    assert _status(code) == "trial"


def test_unknown_code_and_illegal_transition(capsys):
    expert = create_user((KNOWLEDGE_EXPERT,))[0]
    admin = create_user((KNOWLEDGE_ADMIN,))[0]
    code = _make(expert, status="candidate")
    assert cli_main(["kb-source-transition", "--code", "SRC-NOPE-999", "--to", "active", "--by", admin]) == 3
    assert cli_main(["kb-source-transition", "--code", code, "--to", "active", "--by", admin]) == 3
    assert _status(code) == "candidate"
    err = capsys.readouterr().err
    assert "SRC-NOPE-999" in err and "候选不能直接转正式" in err


def test_registrant_cannot_self_approve():
    admin = create_user((KNOWLEDGE_ADMIN,))[0]
    code = _make(admin)
    assert cli_main(["kb-source-transition", "--code", code, "--to", "active", "--by", admin]) == 3
    assert _status(code) == "trial"


def test_batch_partial_failure(tmp_path, capsys):
    expert = create_user((KNOWLEDGE_EXPERT,))[0]
    admin = create_user((KNOWLEDGE_ADMIN,))[0]
    ok1, ok2, bad = _make(expert), _make(expert), _make(expert, status="candidate")
    f = tmp_path / "codes.txt"
    f.write_text(f"{ok1}\n\n{bad}\nSRC-NOPE-998\n{ok2}\n", encoding="utf-8")
    assert cli_main(["kb-source-transition", "--codes-file", str(f), "--to", "active", "--by", admin]) == 3
    assert _status(ok1) == "active" and _status(ok2) == "active" and _status(bad) == "candidate"
    assert "成功 2，失败 2" in capsys.readouterr().out


def test_dry_run_writes_nothing(capsys):
    expert = create_user((KNOWLEDGE_EXPERT,))[0]
    admin = create_user((KNOWLEDGE_ADMIN,))[0]
    code = _make(expert)
    with SessionLocal() as db:
        n_events = len(db.scalars(select(KbSourceEvent)).all())
        n_audit = len(db.scalars(select(AuditLog)).all())
    assert cli_main(["kb-source-transition", "--code", code, "--to", "active", "--by", admin, "--dry-run"]) == 0
    assert _status(code) == "trial"
    with SessionLocal() as db:
        assert len(db.scalars(select(KbSourceEvent)).all()) == n_events
        assert len(db.scalars(select(AuditLog)).all()) == n_audit
    assert "dry-run" in capsys.readouterr().out


def test_reason_required_for_retire():
    expert = create_user((KNOWLEDGE_EXPERT,))[0]
    admin = create_user((KNOWLEDGE_ADMIN,))[0]
    code = _make(expert)
    assert cli_main(["kb-source-transition", "--code", code, "--to", "retired", "--by", admin]) == 3
    assert cli_main(["kb-source-transition", "--code", code, "--to", "retired", "--by", admin,
                     "--reason", "来源已停更"]) == 0
    assert _status(code) == "retired"
