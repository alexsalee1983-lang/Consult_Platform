"""#1170：删除确认书生成 Word 文件，导出经 client_files.register() 登记（对客文件工作台 kind=deletion）。"""
import io
import json
import secrets
from datetime import datetime, timedelta, timezone

from docx import Document
from sqlalchemy import select

from app.core import clock
from app.cli import main as cli_main
from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT, PROJECT_LEAD, SECURITY_AUDITOR
from app.main import app
from app.models import AuditLog, Project, ProjectDeletion
from app.project import client_files

from .conftest import create_user, logged_in_client


def _deletion(manager: str, lead: str, confirmed: bool) -> tuple[str, int]:
    code = f"QD-{secrets.token_hex(3).upper()}"
    assert cli_main(["create-project", "--code", code, "--tier", "standard", "--manager", manager]) == 0
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = ProjectDeletion(project_id=p.id, kind="closing", status="confirmed" if confirmed else "pending",
                            requested_by=manager, due_by=clock.today() + timedelta(days=10),
                            confirmed_by=lead if confirmed else "",
                            confirmed_at=datetime(2027, 1, 8, 3, 0, tzinfo=timezone.utc) if confirmed else None,
                            flowback="none")
        db.add(d)
        db.commit()
        return code, d.id


def _text(data: bytes) -> str:
    doc = Document(io.BytesIO(data))
    return "\n".join([x.text for x in doc.paragraphs] + [c.text for t in doc.tables for r in t.rows for c in r.cells])


def test_kind_registered():
    assert client_files.KINDS["deletion"] == ("删除确认书", "docx")


def test_certificate_export_and_ledger():
    pm, lead, lead2 = create_user((CONSULTANT,)), create_user((PROJECT_LEAD,)), create_user((PROJECT_LEAD,))
    aud = create_user((SECURITY_AUDITOR,))
    code, did = _deletion(pm[0], lead[0], confirmed=True)
    _, pid = _deletion(pm[0], lead[0], confirmed=False)
    ld, au, c = logged_in_client(app, lead2), logged_in_client(app, aud), logged_in_client(app, pm)
    try:
        url = f"/api/deletions/{did}/certificate"
        assert ld.get(f"/api/deletions/{pid}/certificate").status_code == 409      # 未终确认：还没有确认书
        assert ld.get("/api/deletions/999999/certificate").status_code == 404
        assert au.get(url).status_code == 403                                       # 审计员只读，不导出
        assert c.get(url).status_code == 403
        assert ld.get(f"{url}/exports").json()["exports"] == []

        r = ld.get(url)
        assert r.status_code == 200, r.text
        assert r.headers["X-Export-Version"] == "1" and r.headers["X-Export-Id"]
        assert "DC-0108-" in r.headers["Content-Disposition"] or "filename*" in r.headers["Content-Disposition"]
        text = _text(r.content)
        assert f"DC-0108-{did:02d}" in text and code in text and "删除确认书" in text
        assert "无可回流内容" in text and "甲方（客户）签收" in text
        assert "测评结论" not in text
        assert ld.get(url).headers["X-Export-Version"] == "2"

        ex = ld.get(f"{url}/exports").json()["exports"]
        assert [e["version"] for e in ex] == [2, 1] and {e["kind"] for e in ex} == {"deletion"}
        assert all(e["ref"] == str(did) for e in ex)
        assert au.get(f"{url}/exports").status_code == 200                          # 审计员可看外发登记
        assert c.get(f"{url}/exports").status_code == 403
        # 项目外发登记里也有这条（成员视角，删除执行前）
        assert any(e["kind"] == "deletion" for e in c.get(f"/api/projects/{code}/client-files").json()["exports"])
    finally:
        for x in (ld, au, c):
            x.__exit__(None, None, None)

    with SessionLocal() as db:
        logs = list(db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                      AuditLog.action == client_files.EXPORT_ACTION)))
    assert len(logs) == 2
    d = json.loads(logs[0].detail)
    assert d["kind"] == "deletion" and d["ref"] == str(did) and len(d["sha256"]) == 16
