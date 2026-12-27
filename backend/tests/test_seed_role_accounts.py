"""测试种子账号（六期 #1855）：知识管理员、业务负责人只在测试环境按 .env 种好角色，生产拒绝，写审计。"""
import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.bootstrap import BootstrapError, check_settings, ensure_initial_users
from app.core.config import Settings
from app.core.migrate import upgrade_to_head
from app.core.permissions import KNOWLEDGE_ADMIN, PROJECT_LEAD, roles_of
from app.core.security import new_totp_secret
from app.models import AuditLog, User
from tests.test_prod_startup import PROD_OK

PW = "Seed-acc0unt!pass"


def _seed_env(**kw) -> Settings:
    base = {"app_env": "test", "seed_demo_data": False, "test_account_username": "", "test_account_password": "",
            "test_account_totp_secret": "", "bootstrap_admin_username": "", "bootstrap_admin_password": "",
            "test_kb_admin_username": "kb-admin-t", "test_kb_admin_password": PW,
            "test_kb_admin_totp_secret": new_totp_secret(),
            "test_lead_username": "lead-t", "test_lead_password": PW, "test_lead_totp_secret": new_totp_secret(),
            "test_lead2_username": "lead2-t", "test_lead2_password": PW, "test_lead2_totp_secret": new_totp_secret()}
    return Settings(_env_file=None, **{**base, **kw})


@pytest.fixture()
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'seed.db'}")
    upgrade_to_head(eng)
    with sessionmaker(bind=eng)() as s:
        yield s
    eng.dispose()


def _user(db, name: str) -> User | None:
    return db.scalar(select(User).where(User.username == name))


def test_test_env_seeds_roles_without_approval(db) -> None:
    ensure_initial_users(db, _seed_env())
    kb, lead = _user(db, "kb-admin-t"), _user(db, "lead-t")
    assert kb is not None and lead is not None
    assert roles_of(db, kb.id) == {KNOWLEDGE_ADMIN}
    assert roles_of(db, lead.id) == {PROJECT_LEAD}
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "user.test_account")).all()
    roles = {json.loads(r.detail).get("role") for r in rows}
    assert {KNOWLEDGE_ADMIN, PROJECT_LEAD} <= roles
    assert all(PW not in r.detail for r in rows)


def test_reseed_is_idempotent_and_restores_role(db) -> None:
    from app.core.permissions import set_roles
    s = _seed_env()
    ensure_initial_users(db, s)
    kb = _user(db, "kb-admin-t")
    set_roles(db, kb, set(), granted_by="x")
    db.commit()
    ensure_initial_users(db, s)
    assert db.scalars(select(User).where(User.username == "kb-admin-t")).all() == [kb]
    assert roles_of(db, kb.id) == {KNOWLEDGE_ADMIN}


def test_unconfigured_seeds_nothing(db) -> None:
    ensure_initial_users(db, _seed_env(test_kb_admin_username="", test_kb_admin_password="",
                                       test_lead_username="", test_lead_password="",
                                       test_lead2_username="", test_lead2_password=""))
    assert _user(db, "kb-admin-t") is None and _user(db, "lead-t") is None and _user(db, "lead2-t") is None


def test_half_configured_rejected(db) -> None:
    with pytest.raises(BootstrapError):
        ensure_initial_users(db, _seed_env(test_lead_totp_secret=""))


@pytest.mark.parametrize("override", [{"test_kb_admin_username": "kb"}, {"test_kb_admin_password": PW},
                                      {"test_lead_username": "lead"}, {"test_lead_password": PW},
                                      {"test_lead2_username": "lead2"}, {"test_lead2_password": PW}])
def test_prod_refuses_seed_accounts(override) -> None:
    with pytest.raises(BootstrapError, match="测试账号"):
        check_settings(Settings(_env_file=None, **{**PROD_OK, **override}))


def test_prod_seed_guard_in_ensure(db) -> None:
    with pytest.raises(BootstrapError):
        ensure_initial_users(db, _seed_env(app_env="prod"))
    assert _user(db, "kb-admin-t") is None


def test_second_lead_seeded_for_disposal_final_confirm(db) -> None:
    """#1934：处置终确认要另一位业务负责人，第二位业务负责人种子账号同样直接种好角色、写审计。"""
    ensure_initial_users(db, _seed_env())
    lead, lead2 = _user(db, "lead-t"), _user(db, "lead2-t")
    assert lead2 is not None and lead2.id != lead.id
    assert roles_of(db, lead2.id) == {PROJECT_LEAD}
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "user.test_account")).all()
    assert "TEST_LEAD2" in {json.loads(r.detail).get("seed") for r in rows}


def test_second_lead_half_configured_rejected(db) -> None:
    with pytest.raises(BootstrapError):
        ensure_initial_users(db, _seed_env(test_lead2_totp_secret=""))
