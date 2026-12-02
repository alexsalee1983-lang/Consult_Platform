"""五期 A70 严格档交付件页：客户意见也只收占位符版本（红线 5，不让客户原文经“录入客户意见”进平台）。只用虚拟客户。"""

import secrets

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog, Confirmation, Deliverable, Project, User
from app.project import confirmations as conf
from app.seed import DELIVERABLES

from .conftest import create_user


def _project(tier: str) -> tuple[str, str]:
    code = f"A70-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier=tier)
        p.deliverables = [Deliverable(code=f"D{i + 1}", title=t) for i, t in enumerate(DELIVERABLES)]
        db.add(p)
        db.commit()
    return code, create_user(("consultant",), {code: "manager"})[0]


def _feedback(code: str, username: str, text: str) -> list[Confirmation]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == username))
        d = next(x for x in p.deliverables if x.code == "D4")
        return conf.create_feedback(db, u, p, d, [(None, text)])


RAW = "王经理说核心系统用 Splunk 7.2，原话“夜里没人看”"


def test_strict_feedback_refuses_raw_text():
    code, user = _project("strict")
    with pytest.raises(conf.ConfirmationError) as e:
        _feedback(code, user, RAW)
    assert e.value.status == 422 and "占位符" in str(e.value.detail)
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert db.scalar(select(Confirmation).where(Confirmation.project_id == p.id)) is None
        a = db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "confirmation.create")).all()
        assert [x.result for x in a] == ["blocked"]
        assert "王经理" not in str(a[0].detail) and "Splunk" not in str(a[0].detail)   # 审计不记原文


def test_strict_feedback_accepts_placeholders():
    code, user = _project("strict")
    cards = _feedback(code, user, "【客户】希望写明【系统A】夜间值守人数口径 [S-01]")
    assert len(cards) == 1


def test_standard_feedback_unchanged():
    code, user = _project("standard")
    assert len(_feedback(code, user, "BANK-A 希望写明白班人数口径")) == 1
