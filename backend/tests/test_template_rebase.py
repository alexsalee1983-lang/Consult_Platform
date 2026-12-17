"""六期 A213（#1500）：项目侧“有新版 vN”角标与“按新版重套”（只记版本号，不存副本）。

规则见 app/project/template_rebase.py。只用虚拟数据。
"""
import io

import pytest
from docx import Document
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog, Deliverable, DeliverableSection, Project

from .test_deliverables import _base, _new_project
from .test_doc_templates import _c, _tpl, _upload, mem  # noqa: F401  （mem 是夹具）

pytestmark = pytest.mark.usefixtures("mem")


def _publish(km, lead, body_extra: str = "") -> int:
    """上传并批准一版公司模板；body_extra 加在正文段之后（模板内容变化）。"""
    doc = Document(io.BytesIO(_tpl()))
    if body_extra:
        doc.add_paragraph(body_extra)
    buf = io.BytesIO()
    doc.save(buf)
    r = _upload(km, buf.getvalue(), note="升版")
    assert r.status_code == 201, r.text
    vid = r.json()["id"]
    assert lead.post(f"/api/settings/templates/{vid}/approve").status_code == 200
    return vid


def _setup():
    km, lead = _c(("knowledge_admin",)), _c(("project_lead",))
    code = _new_project()
    pm = _c(("consultant",), {code: "manager"})
    member = _c(("consultant",), {code: "member"})
    pm.put(f"{_base(code)}/outline", json={"titles": ["现状", "差距分析"]})
    pm.put(f"{_base(code)}/sections/1", json={"body": "SOC 现有 6 人（虚拟）。[推断]", "note": "初稿"})
    pm.put(f"{_base(code)}/sections/2", json={"body": "夜间无人值守（虚拟）。[推断]", "note": "初稿"})
    return km, lead, code, pm, member


def _url(code: str, what: str) -> str:
    return f"/api/projects/{code}/templates/{what}"


def test_badge_after_new_version_and_rebase_marks_only():
    km, lead, code, pm, member = _setup()
    v1 = _publish(km, lead)
    assert pm.get(f"{_base(code)}/export").status_code == 200          # 用 v1 导出：记版本号
    assert pm.get(_url(code, "updates")).json()["items"] == []
    v2 = _publish(km, lead, body_extra="差距分析")                      # 模板内容涉及“差距分析”一章
    r = member.get(_url(code, "updates"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["latest"] == v2 and body["can_rebase"] is False
    [it] = body["items"]
    assert it["code"] == "D4" and it["used"] == v1 and it["latest"] == v2
    assert it["label"] == f"有新版 v{v2}" and it["locked"] is False
    assert any(x["part"] == "封面与正文" for x in it["diff"])

    assert member.post(_url(code, "rebase"), json={"code": "D4"}).status_code == 403   # 成员只读
    r = pm.post(_url(code, "rebase"), json={"code": "D4"})
    assert r.status_code == 200, r.text
    assert r.json()["rebased"] == [{"code": "D4", "from": v1, "to": v2, "marked": 1}]
    assert pm.get(_url(code, "updates")).json()["items"] == []          # 角标消失
    with SessionLocal() as db:
        d = db.scalar(select(Deliverable).join(Project).where(Project.code == code, Deliverable.code == "D4"))
        secs = {s.seq: s for s in db.scalars(select(DeliverableSection).where(DeliverableSection.deliverable_id == d.id))}
        assert secs[2].stale_reason and not secs[1].stale_reason      # 只标对应章，不改正文、不调模型
        assert secs[1].current_version == 1 and secs[2].current_version == 1
        a = db.scalars(select(AuditLog).where(AuditLog.action == "template.project.rebase")
                       .order_by(AuditLog.id.desc())).first()
        assert a.result == "allowed" and f'"to_version": {v2}' in a.detail and "差距分析" not in a.detail


def test_signed_or_sent_locked_and_rebase_refused():
    km, lead, code, pm, _ = _setup()
    _publish(km, lead)
    pm.get(f"{_base(code)}/export")
    _publish(km, lead, body_extra="附录")
    with SessionLocal() as db:
        d = db.scalar(select(Deliverable).join(Project).where(Project.code == code, Deliverable.code == "D4"))
        d.status = "signed"
        db.commit()
    [it] = pm.get(_url(code, "updates")).json()["items"]
    assert it["locked"] is True and "更正或变更" in it["hint"]
    r = pm.post(_url(code, "rebase"), json={"code": "D4"})
    assert r.status_code == 409 and "更正或变更" in r.json()["detail"]
    assert pm.post(_url(code, "rebase"), json={}).json()["rebased"] == []    # 全部重套时跳过已签


def test_unexported_uses_latest_and_client_template_unaffected():
    km, lead, code, pm, _ = _setup()
    _publish(km, lead)
    _publish(km, lead, body_extra="新版")
    assert pm.get(_url(code, "updates")).json()["items"] == []          # 还没生成：生成时直接用新版
    pm.get(f"{_base(code)}/export")
    assert pm.get(_url(code, "updates")).json()["items"] == []
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "deliverable.export", AuditLog.project_code == code)
                       .order_by(AuditLog.id.desc())).first()
        assert '"template_version": ' in a.detail
    # 客户模板：不受公司升版影响
    f = {"file": ("客户模板.docx", _tpl(cover="客户指定母版"), "application/octet-stream")}
    assert pm.post(f"/api/projects/{code}/client-template", files=f).status_code == 201
    _publish(km, lead, body_extra="再升一版")
    body = pm.get(_url(code, "updates")).json()
    assert body["client_template"] is True and body["items"] == []


def test_non_member_404():
    _, _, code, _, _ = _setup()
    other = _c(("consultant",), {_new_project(): "manager"})
    assert other.get(_url(code, "updates")).status_code == 404
    assert other.post(_url(code, "rebase"), json={}).status_code == 404
