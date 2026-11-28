"""四期 A38：结项复盘节点、两步提交与结项核对清单（docs/交付链输入输出方案.md 8.3）。

预览去标识结果（项目经理）→ 提交知识中心（预览后才可点，经投料箱以项目沉淀投料）；“本项目无可沉淀”须写理由；
不同意经验积累（flowback_allowed=False）或严格档时不能预览、不能提交，只能跳过；
复盘提交或跳过之前不能登记验收（结项）；核对清单含未处理修订指令与复盘状态；审计不记正文。
"""
from __future__ import annotations

import json
from datetime import date

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Customization, KbUpload, Project, SectionVersion, SignOff
from app.services import storage

from .conftest import create_user, logged_in_client
from .test_revision_mining import DRAFT, SIGNED
from .test_runs import _new_project


def _seed_signed_d4(code: str) -> None:
    """D4 已签署：第 1 章 Agent 初稿被专家删改、补充，挖得出候选。"""
    from app.models import DeliverableSection

    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = next(x for x in p.deliverables if x.code == "D4")
        d.status = "signed"
        s = DeliverableSection(deliverable_id=d.id, seq=1, title=f"{code} 现状概述", current_version=2, created_by="u")
        s.versions = [
            SectionVersion(version=1, body=DRAFT, char_count=1, body_sha="x", author="u", agent_code="writer"),
            SectionVersion(version=2, body=SIGNED, char_count=1, body_sha="x", author="u", agent_code=""),
        ]
        db.add(s)
        db.flush()
        db.add(SignOff(project_id=p.id, deliverable_id=d.id, action="sign", revision=2, versions={"1": 2}, actor="pm"))
        db.commit()


@pytest.fixture()
def s3(monkeypatch):
    saved: dict = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, ct="": saved.__setitem__((area, key), data))
    return saved


@pytest.fixture()
def pm():
    code = _new_project()
    mgr = create_user(("consultant",), {code: "manager"})
    mem = create_user(("consultant",), {code: "member"})
    c, m = logged_in_client(app, mgr), logged_in_client(app, mem)
    yield code, c, m
    c.__exit__(None, None, None)
    m.__exit__(None, None, None)


def _u(code: str, tail: str) -> str:
    return f"/api/projects/{code}/retro/{tail}"


def test_preview_then_submit_goes_to_knowledge_intake(pm, s3):
    code, c, m = pm
    _seed_signed_d4(code)
    assert c.post(_u(code, "submit"), json={"items": [{"title": "t", "text": "x"}]}).status_code == 409  # 未预览
    assert m.post(_u(code, "preview")).status_code == 403                        # 只有项目经理
    r = c.post(_u(code, "preview"))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert items and all(code not in json.dumps(i, ensure_ascii=False) for i in items)   # 项目代号已换成【客户】
    assert any("【客户】" in i["text"] or "【客户】" in i["title"] for i in items)
    assert {"id", "kind_name", "title", "text"} <= set(items[0])

    # 顾问改一条、取消勾选其余（只提交送来的条目）
    edited = [{"title": items[0]["title"], "text": items[0]["text"] + "\n补充：夜班值守要写进制度。"}]
    assert m.post(_u(code, "submit"), json={"items": edited}).status_code == 403
    assert c.post(_u(code, "submit"), json={"items": []}).status_code == 422
    r = c.post(_u(code, "submit"), json={"items": edited})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["retro"]["state"] == "submitted" and body["retro"]["upload_id"]
    data = next(v for v in s3.values()).decode("utf-8")
    assert "夜班值守" in data and code not in data
    with SessionLocal() as db:
        up = db.get(KbUpload, body["retro"]["upload_id"])
        assert up.source_project == code
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action.like("project.retro%"))).all()
        assert {x.action for x in logs} >= {"project.retro_preview", "project.retro_submit"}
        assert all("夜班值守" not in x.detail for x in logs)
        sub = next(x for x in logs if x.action == "project.retro_submit" and x.result == "allowed")
        assert json.loads(sub.detail)["deid_confirmed_by"] and json.loads(sub.detail)["items"] == 1
    assert c.post(_u(code, "submit"), json={"items": edited}).status_code == 409      # 已提交不重复


def test_submit_rejects_confidential_and_restores_code(pm, s3):
    code, c, _ = pm
    _seed_signed_d4(code)
    assert c.post(_u(code, "preview")).status_code == 200
    bad = [{"title": "口令", "text": "管理员口令 password=Admin@12345"}]
    assert c.post(_u(code, "submit"), json={"items": bad}).status_code == 422
    r = c.post(_u(code, "submit"), json={"items": [{"title": f"{code} 的做法", "text": f"{code} 夜班无人值守"}]})
    assert r.status_code == 200, r.text
    data = next(v for v in s3.values()).decode("utf-8")
    assert code not in data and "【客户】" in data


def test_no_consent_or_strict_only_skip(pm):
    code, c, _ = pm
    with SessionLocal() as db:
        db.scalar(select(Project).where(Project.code == code)).flowback_allowed = False
        db.commit()
    r = c.get(f"/api/projects/{code}/closeout")
    assert r.json()["retro"]["can_submit"] is False
    assert c.post(_u(code, "preview")).status_code == 409
    assert c.post(_u(code, "skip"), json={"reason": " "}).status_code == 422          # 须写理由
    r = c.post(_u(code, "skip"), json={"reason": "客户未同意经验积累"})
    assert r.status_code == 200 and r.json()["retro"]["state"] == "skipped"
    assert c.post(_u(code, "skip"), json={"reason": "再来一次"}).status_code == 409
    with SessionLocal() as db:
        log = db.scalar(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "project.retro_skip"))
        assert json.loads(log.detail)["reason_len"] == len("客户未同意经验积累") and "客户未同意" not in log.detail


def test_acceptance_requires_retro_and_checklist_lists_it(pm):
    code, c, m = pm
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(Customization(project_id=p.id, source="chat", kind="wording", text="称呼统一", status="pending_pm",
                             created_by="u"))
        db.commit()
    body = c.get(f"/api/projects/{code}/closeout").json()
    assert body["retro"]["state"] == "" and body["ready"] is False
    assert [x["text"] for x in body["open_customizations"]] == ["称呼统一"]
    acc = {"accepted_on": date.today().isoformat()}
    r = c.post(f"/api/projects/{code}/acceptance", json=acc)
    assert r.status_code == 409 and "复盘" in r.json()["detail"]
    assert m.post(_u(code, "skip"), json={"reason": "x"}).status_code == 403
    assert c.post(_u(code, "skip"), json={"reason": "本项目为小额复测，无新做法"}).status_code == 200
    assert c.post(f"/api/projects/{code}/acceptance", json=acc).status_code == 200
    assert c.post(f"/api/projects/{code}/acceptance", json=acc).status_code == 200    # 更正验收日不再卡


def test_non_member_404(pm):
    code, _, _ = pm
    other = logged_in_client(app, create_user(("consultant",)))
    try:
        for tail, body in (("preview", None), ("submit", {"items": []}), ("skip", {"reason": "x"})):
            assert other.post(_u(code, tail), json=body).status_code == 404
    finally:
        other.__exit__(None, None, None)
