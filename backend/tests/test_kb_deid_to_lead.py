"""#969 AD33：去标识确认——上传者之外没有在用的知识管理员时，转咨询业务负责人审批卡，不再卡死。"""
import uuid

import pytest

from app.core.db import SessionLocal
from app.kb import deid_flow
from app.main import app
from app.models import KbDeidReport, KbUpload
from app.services import storage

from .conftest import create_user, logged_in_client


@pytest.fixture()
def only_admin(monkeypatch):
    """模拟单知识管理员部署：在用的知识管理员只有 holder 里这几位。"""
    holder: set[str] = set()
    monkeypatch.setattr(deid_flow, "knowledge_admins", lambda db: set(holder))
    monkeypatch.setattr(storage, "delete", lambda area, key: None)
    return holder


def _pending(uploader: str, conclusion: str = "有条件通过") -> int:
    tag = uuid.uuid4().hex[:10]
    with SessionLocal() as db:
        up = KbUpload(object_key=f"intake/ad33-{tag}.md", filename="复盘.md", sha256=tag, status="deid_pending",
                      uploaded_by=uploader)
        db.add(up)
        db.flush()
        db.add(KbDeidReport(upload_id=up.id, status="pending", agent_status="ok", conclusion=conclusion,
                            risk_level="低", created_by=uploader, safe_filename="复盘.md"))
        db.commit()
        return up.id


def _tasks(c) -> list[int]:
    return [t["ref_id"] for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "deid"]


def test_single_admin_upload_goes_to_lead_card_and_lead_decides(only_admin):
    admin = create_user(("knowledge_admin",))
    lead = create_user(("project_lead",))
    only_admin.add(admin[0])
    uid = _pending(admin[0])
    with logged_in_client(app, admin) as a, logged_in_client(app, lead) as ld:
        assert a.post(f"/api/kb/intake/{uid}/deid/decision", json={"decision": "pass"}).status_code == 403
        r = ld.get(f"/api/kb/intake/{uid}/deid")
        assert r.status_code == 200 and r.json()["to_lead"] is True
        assert uid in _tasks(ld)
        r = ld.post(f"/api/kb/intake/{uid}/deid/decision", json={"decision": "pass", "comment": "已核"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "passed"
    with SessionLocal() as db:
        assert db.get(KbUpload, uid).status == "deid_passed"


def test_second_admin_present_lead_cannot_decide(only_admin):
    admin, admin2 = create_user(("knowledge_admin",)), create_user(("knowledge_admin",))
    lead = create_user(("project_lead",))
    only_admin.update({admin[0], admin2[0]})
    uid = _pending(admin[0])
    with logged_in_client(app, lead) as ld:
        assert ld.get(f"/api/kb/intake/{uid}/deid").status_code == 404        # 未转负责人，负责人看不到
        assert uid not in _tasks(ld)
        assert ld.post(f"/api/kb/intake/{uid}/deid/decision", json={"decision": "pass"}).status_code == 404


def test_lead_uploader_cannot_self_confirm(only_admin):
    lead = create_user(("project_lead", "knowledge_expert"))
    other_lead = create_user(("project_lead",))
    uid = _pending(lead[0])                                    # 没有任何知识管理员
    with logged_in_client(app, lead) as me, logged_in_client(app, other_lead) as ol:
        assert me.post(f"/api/kb/intake/{uid}/deid/decision", json={"decision": "pass"}).status_code == 403
        assert uid not in _tasks(me)                            # 自己上传的卡对自己隐藏
        assert uid in _tasks(ol)


def test_lead_cannot_pass_agent_reject_and_non_lead_forbidden(only_admin):
    admin = create_user(("knowledge_admin",))
    lead, consultant = create_user(("project_lead",)), create_user(("consultant",))
    only_admin.add(admin[0])
    uid = _pending(admin[0], conclusion="退回")
    with logged_in_client(app, lead) as ld, logged_in_client(app, consultant) as c:
        assert c.post(f"/api/kb/intake/{uid}/deid/decision", json={"decision": "pass"}).status_code == 404
        assert ld.post(f"/api/kb/intake/{uid}/deid/decision", json={"decision": "pass"}).status_code == 409
        r = ld.post(f"/api/kb/intake/{uid}/deid/decision", json={"decision": "reject"})
        assert r.status_code == 200 and r.json()["status"] == "rejected"


def test_to_lead_helper():
    with SessionLocal() as db:
        up = KbUpload(object_key="x", filename="x", sha256="x", status="deid_pending", uploaded_by="u1")
        assert deid_flow.to_lead(db, up, {"u1"}) and deid_flow.to_lead(db, up, set())
        assert not deid_flow.to_lead(db, up, {"u1", "u2"})
        up.status = "deid_passed"
        assert not deid_flow.to_lead(db, up, set())
