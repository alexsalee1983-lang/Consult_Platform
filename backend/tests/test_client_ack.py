"""五期 A69：D4、D5 客户确认记录（app/project/client_ack.py，docs/交付链人机分工与页面.md 第七节 8）。
轻量关口证据，不加签字流程；接到 A66 冻结点：下游签署前上游须有晚于最近签署的确认记录。虚拟客户，模型打桩。"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal, utcnow
from app.models import AuditLog, ClientAck, Deliverable, Project, ProjectConsent, SignOff, SummaryCard
from app.project import client_ack
from app.services import storage

from .test_a26_deliv import _draft, _url, model, team  # noqa: F401  model、team 是 fixture
from .test_freeze_impact import _sign

CRLF = chr(13) + chr(10)
MAIL = CRLF.join(["Subject: D4 ack", "Content-Type: text/plain; charset=utf-8", "",
                  "BANK-A 确认 D4 全文无异议。"]).encode()


@pytest.fixture()
def store(monkeypatch):
    saved: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, content_type="": saved.__setitem__(key, data))
    return saved


def _ack(c, code: str, dcode: str = "D4", *, data: bytes = MAIL, name: str = "确认.eml", source: str = "email",
         role: str = "security_head", on: str | None = None, scope: str = "全文", card: str = ""):
    form = {"source": source, "role": role, "confirmed_on": on or clock.today().isoformat(), "scope": scope, "card": card}
    files = {"file": (name, data, "application/octet-stream")} if data else None
    return c.post(_url(code, dcode, "client-acks"), data=form, files=files)


def test_downstream_sign_waits_for_upstream_client_ack(team, model, store):  # noqa: F811
    code, _, member, mgr, _ = team
    _draft(member, code, "D4")
    assert _ack(member, code).status_code == 409                 # 签署后才能登记
    assert _sign(member, mgr, code, "D4").status_code == 200
    _draft(member, code, "D5")
    r = _sign(member, mgr, code, "D5")
    assert r.status_code == 409 and any("D4" in x and "客户确认记录" in x for x in r.json()["detail"]["reasons"])

    r = _ack(member, code)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["source"], body["role_name"], body["scope"]) == ("email", "安全负责人", "全文")
    assert len(store) == 1 and next(iter(store)).startswith(f"{code}/client-acks/")
    st = member.get(_url(code, "D4", "client-acks")).json()
    assert st["applies"] and st["confirmed"] and len(st["acks"]) == 1
    reasons = member.get(_url(code, "D5", "signoff")).json()["reasons"]
    assert not any("客户确认记录" in x for x in reasons)
    assert _ack(member, code).status_code == 409                 # 同一文件不重复登记

    # 审计不记原文和文件名
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "project.client_ack",
                                                 AuditLog.project_code == code)).all()
        assert rows and all("BANK" not in str(x.detail) and "确认.eml" not in str(x.detail) for x in rows)

    # 上游重签（客户意见重开后再签）：旧记录不再算数
    with SessionLocal() as db:
        d = db.scalar(select(Deliverable).join(Project).where(Project.code == code, Deliverable.code == "D4"))
        db.add(SignOff(project_id=d.project_id, deliverable_id=d.id, action="sign", revision=d.revision, versions={},
                       actor="mgr", created_at=utcnow() + timedelta(seconds=5)))
        db.commit()
    reasons = member.get(_url(code, "D5", "signoff")).json()["reasons"]
    assert any("D4" in x and "客户确认记录" in x for x in reasons)


def test_ack_rejects_bad_input_and_guard_hits(team, model, store):  # noqa: F811
    code, _, member, mgr, _ = team
    _draft(member, code, "D4")
    assert _sign(member, mgr, code, "D4").status_code == 200
    assert _ack(member, code, "D3").status_code == 422          # 只用于 D4、D5
    assert _ack(member, code, role="张三").status_code == 422    # 角色只取固定选项
    assert _ack(member, code, on=(clock.today() + timedelta(days=1)).isoformat()).status_code == 422
    assert _ack(member, code, source="phone").status_code == 422
    assert _ack(member, code, name="x.exe").status_code == 422
    assert _ack(member, code, data=b"").status_code == 422
    r = _ack(member, code, data="会议纪要：口令 Abc@12345 已改".encode(), name="纪要.txt", source="minutes")
    assert r.status_code == 422 and "机密级" in r.json()["detail"]
    assert _ack(member, code, scope="口令 Abc@12345").status_code == 422
    assert store == {}                                           # 命中的一律不保存
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert db.scalar(select(ClientAck.id).where(ClientAck.project_id == p.id)) is None


def test_strict_tier_only_takes_summary_card(team, model, store):  # noqa: F811
    code, _, member, mgr, _ = team
    _draft(member, code, "D4")
    assert _sign(member, mgr, code, "D4").status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.tier = "strict"
        consent = ProjectConsent(project_id=p.id, doc_ref="TY-2026-01", signed_on=clock.today(), recorded_by="mgr")
        db.add(consent)
        db.flush()
        db.add(SummaryCard(project_id=p.id, consent_id=consent.id, code="S-01", seq=1, item="安全运营",
                           finding="已确认", client_reviewed_on=clock.today(), sha256="a" * 64, uploaded_by="mgr"))
        db.commit()
    r = _ack(member, code)
    assert r.status_code == 422 and "严格保护" in r.json()["detail"]
    assert _ack(member, code, data=b"", card="S-09").status_code == 422
    r = _ack(member, code, data=b"", card="s-01")
    assert r.status_code == 201, r.text
    assert (r.json()["source"], r.json()["card"], r.json()["size"]) == ("card", "S-01", 0)
    assert store == {}


def test_not_required_when_upstream_untouched_and_project_delete_clears(team, model, store):  # noqa: F811
    code, _, member, mgr, _ = team
    _draft(member, code, "D5")                                   # D4 没写过：不要求 D4 的确认记录
    reasons = member.get(_url(code, "D5", "signoff")).json()["reasons"]
    assert not any("客户确认记录" in x for x in reasons)
    _draft(member, code, "D4")
    assert _sign(member, mgr, code, "D4").status_code == 200
    assert _ack(member, code).status_code == 201
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert client_ack.delete_for_project(db, p.id) == 1
        db.commit()
        assert db.scalar(select(ClientAck.id).where(ClientAck.project_id == p.id)) is None
