"""六期 A166：资料删除两步确认流（收尾“处置”节点发起 → 咨询业务负责人终确认 → 删除确认书 DC-编号）。"""
import json
import secrets
from datetime import datetime
from types import SimpleNamespace

from sqlalchemy import select

from app.core import clock
from app.cli import main as cli_main
from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT, PROJECT_LEAD, SECURITY_AUDITOR
from app.main import app
from app.models import AuditLog, Deliverable, Project
from app.project import deletion, disposal
from app.services import storage

from .conftest import create_user, logged_in_client


def _project(manager: str) -> str:
    code = f"QC-{secrets.token_hex(3).upper()}"
    assert cli_main(["create-project", "--code", code, "--tier", "standard", "--manager", manager]) == 0
    return code


def _set(code: str, **kw) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        for k, v in kw.items():
            setattr(p, k, v)
        db.commit()


def sign_all(code: str) -> None:
    """把项目全部交付件置为定稿（signed），满足 #2610 删除前置条件。"""
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        for d in p.deliverables:
            d.status = "signed"
        db.commit()


def test_closing_two_step_flow(monkeypatch):
    monkeypatch.setattr(storage, "enabled", lambda: False)
    archived = {"v": False}
    real_gate = disposal.gate
    monkeypatch.setattr(disposal, "gate", lambda db, p: {**real_gate(db, p), "done": 2 if archived["v"] else 0})
    pm, member = create_user((CONSULTANT,)), create_user((CONSULTANT,))
    lead, aud = create_user((PROJECT_LEAD,)), create_user((SECURITY_AUDITOR,))
    code = _project(pm[0])
    c, m = logged_in_client(app, pm), logged_in_client(app, member)
    ld, au = logged_in_client(app, lead), logged_in_client(app, aud)
    try:
        assert c.put(f"/api/projects/{code}/members/{member[0]}", json={"project_role": "member"}).status_code == 200
        url = f"/api/projects/{code}/deletions/closing"
        st = m.get(url).json()
        assert [s["name"] for s in st["steps"]] == ["验收", "复盘", "归档"]
        assert st["ready"] is False and "验收、复盘、归档" in st["blocked_reason"]
        assert [x["step"] for x in st["chain"]] == ["发起", "整理清单", "核对引用", "终确认"]
        body = {"project_code": code, "declared": True}
        assert c.post(url, json=body).status_code == 409                                  # 前三步未完成

        _set(code, accepted_on=clock.today(), retro_state="skipped")
        assert [s["done"] for s in c.get(url).json()["steps"]] == [True, True, False]
        archived["v"] = True
        sign_all(code)
        assert c.get(url).json()["ready"] is True
        assert m.post(url, json=body).status_code == 403                                  # 只有项目经理
        assert c.post(url, json={**body, "declared": False}).status_code == 422           # 未勾声明
        assert c.post(url, json={**body, "project_code": "BANK-A"}).status_code == 422    # 代号不符
        r = c.post(url, json=body)
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["kind"] == "closing" and d["status"] == "pending" and d["certificate_no"] == ""
        assert c.post(url, json=body).status_code == 409                                  # 已有未完成的申请
        assert c.get(url).json()["request"]["id"] == d["id"]

        # 业务负责人：任务卡“删除终确认”、资料删除页待终确认行
        items = ld.get("/api/my-tasks").json()["tasks"]
        assert any(t.get("title") == f"删除终确认：{code}" for t in items), items
        assert d["id"] in [x["id"] for x in ld.get("/api/deletions").json()]

        # 审计员只读：能看队列和详情，不能确认
        assert d["id"] in [x["id"] for x in au.get("/api/deletions").json()]
        assert au.get(f"/api/deletions/{d['id']}").status_code == 200
        confirm = f"/api/deletions/{d['id']}/confirm"
        assert au.post(confirm, json={"flowback": "none", **body}).status_code == 403

        # 终确认：再输代号 + 声明
        assert ld.post(confirm, json={"flowback": "none"}).status_code == 422
        assert ld.post(confirm, json={"flowback": "none", "project_code": code, "declared": False}).status_code == 422
        assert ld.post(confirm, json={"flowback": "none", "project_code": "X", "declared": True}).status_code == 422
        r = ld.post(confirm, json={"flowback": "none", **body})
        assert r.status_code == 200, r.text
        cert = r.json()["certificate_no"]
        assert cert.startswith("DC-") and cert.endswith(f"-{d['id']:02d}")
        assert cert in [x["certificate_no"] for x in au.get("/api/deletions?status=all").json()]
    finally:
        for x in (c, m, ld, au):
            x.__exit__(None, None, None)

    with SessionLocal() as db:
        logs = list(db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                      AuditLog.action.like("project.deletion.%"))))
    req = [json.loads(a.detail or "{}") for a in logs if a.action == "project.deletion.request" and a.result == "allowed"]
    assert req and req[0]["kind"] == "closing"
    conf = [json.loads(a.detail or "{}") for a in logs if a.action == "project.deletion.confirm" and a.result == "allowed"]
    assert conf and conf[0]["certificate_no"] == cert
    assert all(code not in (a.detail or "").replace(f'"{code}"', "") for a in logs)   # 不记原文：输入的代号与声明不进明细


def test_closing_requires_all_deliverables_final(monkeypatch):
    """#2610（#2428 选 B）：有一件交付件未定稿时 ready=false，缺项只含编号和名称；发起 409。"""
    monkeypatch.setattr(storage, "enabled", lambda: False)
    real_gate = disposal.gate
    monkeypatch.setattr(disposal, "gate", lambda db, p: {**real_gate(db, p), "done": 2})
    pm = create_user((CONSULTANT,))
    code = _project(pm[0])
    _set(code, accepted_on=clock.today(), retro_state="skipped")
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        if not p.deliverables:
            p.deliverables.append(Deliverable(code="D4", title="差距分析报告"))
        for d in p.deliverables:
            d.status = "signed"
        left = sorted(p.deliverables, key=lambda d: d.id)[0]
        left.status = "review"
        left_code, left_title = left.code, left.title
        db.commit()
    url = f"/api/projects/{code}/deletions/closing"
    c = logged_in_client(app, pm)
    try:
        st = c.get(url).json()
        assert [s["done"] for s in st["steps"]] == [True, True, True]
        assert st["ready"] is False
        assert st["missing_deliverables"] == [{"code": left_code, "title": left_title}]   # 不含正文
        assert "交付件" in st["blocked_reason"] and "定稿" in st["blocked_reason"]
        assert c.post(url, json={"project_code": code, "declared": True}).status_code == 409
        sign_all(code)
        st = c.get(url).json()
        assert st["ready"] is True and st["missing_deliverables"] == [] and st["blocked_reason"] == ""
    finally:
        c.__exit__(None, None, None)


def test_certificate_no_format():
    assert deletion.certificate_no(SimpleNamespace(id=7, confirmed_at=None)) == ""
    assert deletion.certificate_no(SimpleNamespace(id=7, confirmed_at=datetime(2027, 1, 8, 3, 0))) == "DC-0108-07"
