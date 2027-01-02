"""六期 #1873（总成 F.10 续第六批）：收尾与资料删除（5.10，`p59-wrapup`）、严格保护五步页（5.11，`strict`）后端条件。
测试名带 AC 编号；只用虚拟客户（项目代号随机后缀，标准档 / 严格档各一）。"""
import json
import secrets

import pytest
from sqlalchemy import select

from app.core import clock
from app.cli import main as cli_main
from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT, PROJECT_LEAD
from app.main import app
from app.models import AuditLog, Project
from app.project import disposal
from app.services import storage

from .conftest import create_user, logged_in_client


def _project(manager: str, tier: str = "standard", prefix: str = "BANK") -> str:
    code = f"{prefix}-{secrets.token_hex(3).upper()}"
    assert cli_main(["create-project", "--code", code, "--tier", tier, "--manager", manager]) == 0
    return code


def _ready(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.accepted_on, p.retro_state = clock.today(), "skipped"
        for d in p.deliverables:               # #2610：删除前置条件含交付件全部定稿
            d.status = "signed"
        db.commit()


def test_ac_wrapup_06_same_person_cannot_final_confirm_closing(monkeypatch):
    """AC-p59-wrapup-06：发起人即使兼有业务负责人角色，也不能终确认自己发起的收尾删除。"""
    monkeypatch.setattr(storage, "enabled", lambda: False)
    real_gate = disposal.gate
    monkeypatch.setattr(disposal, "gate", lambda db, p: {**real_gate(db, p), "done": 2})
    both = create_user((CONSULTANT, PROJECT_LEAD))
    code = _project(both[0])
    _ready(code)
    c = logged_in_client(app, both)
    try:
        body = {"project_code": code, "declared": True}
        r = c.post(f"/api/projects/{code}/deletions/closing", json=body)
        assert r.status_code == 201, r.text
        did = r.json()["id"]
        assert c.post(f"/api/deletions/{did}/confirm", json={"flowback": "none", **body}).status_code == 403
        assert c.get(f"/api/projects/{code}/deletions/closing").json()["request"]["status"] == "pending"
    finally:
        c.__exit__(None, None, None)
    with SessionLocal() as db:
        logs = list(db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                      AuditLog.action.like("project.deletion.%"))))
    denied = [json.loads(a.detail or "{}") for a in logs if a.action == "project.deletion.confirm" and a.result == "denied"]
    assert denied and denied[0].get("reason") == "same_person"
    # AC-p59-wrapup-14：审计不记声明原文与输入的代号
    assert all("本人确认" not in (a.detail or "") and "declared" not in (a.detail or "") for a in logs)


NON_MEMBER = [
    ("GET", "closeout"), ("GET", "deletions/closing"), ("POST", "deletions/closing"),
    ("GET", "disposal"), ("POST", "disposal/confirm"), ("POST", "retro/preview"), ("POST", "retro/skip"),
]


@pytest.mark.parametrize("method,path", NON_MEMBER)
def test_ac_wrapup_12_non_member_404(method, path):
    """AC-p59-wrapup-12：非项目成员访问收尾各取数与写接口一律 404，不出项目名。"""
    pm, outsider = create_user((CONSULTANT,)), create_user((CONSULTANT,))
    code = _project(pm[0])
    o = logged_in_client(app, outsider)
    try:
        url = f"/api/projects/{code}/{path}"
        body = {"project_code": code, "declared": True, "reason": "本项目无可沉淀的内容"}
        r = o.get(url) if method == "GET" else o.post(url, json=body)
        assert r.status_code == 404, r.text
        assert code not in r.text
    finally:
        o.__exit__(None, None, None)


def test_ac_wrapup_10_strict_retro_only_no_candidates():
    """AC-p59-wrapup-10 / AC-strict-09：严格保护项目复盘不出沉淀候选，只能“本项目无可沉淀”。"""
    pm = create_user((CONSULTANT,))
    code = _project(pm[0], tier="strict", prefix="GRID")
    c = logged_in_client(app, pm)
    try:
        assert c.get(f"/api/projects/{code}/closeout").json()["retro"]["can_submit"] is False
        r = c.post(f"/api/projects/{code}/retro/preview")
        assert r.status_code == 409 and "严格保护" in r.json()["detail"]
        assert c.post(f"/api/projects/{code}/retro/submit", json={"items": []}).status_code == 409
        r = c.post(f"/api/projects/{code}/retro/skip", json={"reason": "严格保护项目不沉淀"})
        assert r.status_code == 200, r.text
    finally:
        c.__exit__(None, None, None)


def test_ac_strict_08_intake_rejects_strict_project_files():
    """AC-strict-08：投料箱识别来源项目为严格保护直接拒收，写原因；不存、不解析，审计只记类别与大小。"""
    pm = create_user((CONSULTANT,))
    code = _project(pm[0], tier="strict", prefix="GRID")
    c = logged_in_client(app, pm)
    try:
        r = c.post("/api/kb/intake", files={"file": ("x.md", "# 值班制度\n夜间值守".encode(), "text/markdown")},
                   data={"project": code})
        assert r.status_code == 422 and "严格保护" in r.json()["detail"]
    finally:
        c.__exit__(None, None, None)
    with SessionLocal() as db:
        a = db.scalar(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "kb.intake",
                                             AuditLog.result == "blocked"))
    assert a is not None
    d = json.loads(a.detail or "{}")
    assert d.get("reason") == "strict_tier" and "值班制度" not in (a.detail or "")
