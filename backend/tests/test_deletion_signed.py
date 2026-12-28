"""#2046：删除确认书登记客户签收日（signed_on）；业务负责人登记，安全审计员只读，审计只记编号与日期。"""
import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT, PROJECT_LEAD, SECURITY_AUDITOR
from app.main import app
from app.models import AuditLog, ProjectDeletion
from app.project import deletion as svc

from .conftest import create_user, logged_in_client
from .test_deletion_certificate import _deletion


def test_signed_on_register_and_list():
    pm, lead, aud = create_user((CONSULTANT,)), create_user((PROJECT_LEAD,)), create_user((SECURITY_AUDITOR,))
    code, did = _deletion(pm[0], lead[0], confirmed=True)
    _, pid = _deletion(pm[0], lead[0], confirmed=False)
    with SessionLocal() as db:
        db.get(ProjectDeletion, did).confirmed_at = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)
        db.commit()
    ld, au, c = logged_in_client(app, lead), logged_in_client(app, aud), logged_in_client(app, pm)
    try:
        url = f"/api/deletions/{did}/signed"
        row = next(x for x in ld.get("/api/deletions?status=all").json() if x["id"] == did)
        assert row["signed_on"] is None and row["certificate_status"] == "待客户签收"

        assert au.post(url, json={"signed_on": "2026-12-02"}).status_code == 403     # 审计员只读
        assert c.post(url, json={"signed_on": "2026-12-02"}).status_code == 403
        assert ld.post("/api/deletions/999999/signed", json={"signed_on": "2026-12-02"}).status_code == 404
        assert ld.post(f"/api/deletions/{pid}/signed", json={"signed_on": "2026-12-02"}).status_code == 409  # 未终确认
        future = (clock.today() + timedelta(days=1)).isoformat()
        assert ld.post(url, json={"signed_on": future}).status_code == 422
        assert ld.post(url, json={"signed_on": "2026-11-30"}).status_code == 422    # 早于终确认

        r = ld.post(url, json={"signed_on": "2026-12-02"})
        assert r.status_code == 200, r.text
        assert r.json()["signed_on"] == "2026-12-02" and r.json()["certificate_status"] == "已签收"
        for cl in (ld, au):
            row = next(x for x in cl.get("/api/deletions?status=all").json() if x["id"] == did)
            assert row["signed_on"] == "2026-12-02" and row["certificate_status"] == "已签收"
        assert au.get(f"/api/deletions/{did}").json()["signed_on"] == "2026-12-02"
    finally:
        for x in (ld, au, c):
            x.__exit__(None, None, None)

    with SessionLocal() as db:
        assert db.get(ProjectDeletion, did).signed_on == date(2026, 12, 2)
        logs = list(db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                      AuditLog.action == "project.deletion.signed")))
    assert [x.result for x in logs] == ["allowed"]
    detail = json.loads(logs[0].detail)
    assert detail["deletion_id"] == did and detail["signed_on"] == "2026-12-02"
    assert detail["certificate_no"] == f"DC-1201-{did:02d}" and "previous" in detail


def test_certificate_status():
    d = ProjectDeletion(id=3)
    assert svc.certificate_status(d) == ""
    d.confirmed_at = datetime(2027, 1, 8, tzinfo=timezone.utc)
    assert svc.certificate_status(d) == "待客户签收"
    d.signed_on = date(2027, 1, 9)
    assert svc.certificate_status(d) == "已签收"
