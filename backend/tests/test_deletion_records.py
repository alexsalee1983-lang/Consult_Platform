"""六期 A151：删除记录对安全审计员只读可见、负责人可导出 Word（合同承诺“甲方要求时提供删除记录”）。"""
import io
import json
import secrets
from datetime import UTC, date, datetime, timedelta

from docx import Document
from sqlalchemy import select

from app.core import clock
from app.cli import main as cli_main
from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT, PROJECT_LEAD
from app.main import app
from app.models import AuditLog, Project, ProjectDeletion
from app.project import deletion_records as recs

from .conftest import create_user, logged_in_client

REF = "删函-A151-01"
FORBIDDEN_KEYS = {"request_ref", "cancel_reason", "counts", "scope", "kept", "flowback_refs", "pending_counts", "record"}


def _project(manager: str) -> str:
    code = f"DR-{secrets.token_hex(3).upper()}"
    assert cli_main(["create-project", "--code", code, "--tier", "standard", "--manager", manager]) == 0
    return code


def _deletion(code: str, **kw) -> int:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = ProjectDeletion(project_id=p.id, kind=kw.pop("kind", "early"), status=kw.pop("status", "pending"),
                            requested_by=kw.pop("requested_by", "pm-x"), request_ref=REF,
                            due_by=kw.pop("due_by", clock.today()), **kw)
        db.add(d)
        db.commit()
        return d.id


def _done_at(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 3, 0, tzinfo=UTC)


def test_overdue_rules_and_date_boundary():
    today = date(2026, 12, 8)
    d = ProjectDeletion(status="pending", due_by=today)
    assert recs.is_overdue(d, today) is False                         # 当天到期不算逾期
    d.due_by = today - timedelta(days=1)
    assert recs.is_overdue(d, today) is True                          # 过了应完成日仍未完成
    d = ProjectDeletion(status="done", due_by=today, completed_at=_done_at(today))
    assert recs.is_overdue(d, today + timedelta(days=30)) is False    # 应完成日当天完成算按期
    d.completed_at = _done_at(today + timedelta(days=1))
    assert recs.is_overdue(d, today + timedelta(days=30)) is True     # 晚于应完成日完成算逾期
    d = ProjectDeletion(status="cancelled", due_by=today - timedelta(days=9))
    assert recs.is_overdue(d, today) is False                         # 已撤销不算逾期


def test_auditor_reads_deletion_records_without_content():
    pm = create_user((CONSULTANT,))
    code = _project(pm[0])
    late = clock.today() - timedelta(days=3)
    open_id = _deletion(code, due_by=late)
    done_id = _deletion(code, status="done", due_by=late, requested_by="lead-x", confirmed_by="lead-x",
                        confirmed_at=_done_at(late), completed_at=_done_at(late), counts={"evidences": 2})
    auditor, lead, member = (create_user(("security_auditor",)), create_user((PROJECT_LEAD,)),
                             create_user((CONSULTANT,), {code: "member"}))
    a, ld, m = (logged_in_client(app, x) for x in (auditor, lead, member))
    try:
        assert ld.get("/api/audit/deletions").status_code == 403       # 负责人用自己的队列
        assert m.get("/api/audit/deletions").status_code == 403        # 项目成员 / 顾问
        r = a.get("/api/audit/deletions")
        assert r.status_code == 200, r.text
        rows = {x["id"]: x for x in r.json()}
        o, dn = rows[open_id], rows[done_id]
        for row in (o, dn):
            assert not FORBIDDEN_KEYS & set(row), row
            assert REF not in json.dumps(row, ensure_ascii=False)
        assert o["project_code"] == code and o["kind_name"] == "客户书面要求提前删除"
        assert o["overdue"] is True and o["completed_on"] is None and o["backups_purged_by"] is None
        assert o["same_person"] is False
        assert dn["same_person"] is True and dn["overdue"] is False and dn["completed_on"] == late.isoformat()
        assert dn["backups_purged_by"] == (late + timedelta(days=30)).isoformat()
        assert dn["requested_by"] == "lead-x" and dn["confirmed_by"] == "lead-x"
    finally:
        for x in (a, ld, m):
            x.__exit__(None, None, None)


def test_lead_exports_deletion_records_docx():
    pm = create_user((CONSULTANT,))
    code = _project(pm[0])
    day = clock.today() - timedelta(days=5)
    did = _deletion(code, status="done", due_by=day, confirmed_by="lead-y", confirmed_at=_done_at(day),
                    completed_at=_done_at(day), counts={"evidences": 3, "section_versions": 4, "messages": 0})
    lead, auditor = create_user((PROJECT_LEAD,)), create_user(("security_auditor",))
    pmc, ld, a = logged_in_client(app, pm), logged_in_client(app, lead), logged_in_client(app, auditor)
    try:
        url = f"/api/deletions/export?project={code}"
        assert pmc.get("/api/deletions/export").status_code == 403     # 项目经理不能导出全部（#1150 D18）
        assert a.get(url).status_code == 403                           # 审计员只读列表，不导出
        assert ld.get("/api/deletions/export?project=NO-SUCH").status_code == 404
        r = ld.get(url)
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.wordprocessingml")
        doc = Document(io.BytesIO(r.content))
        text = "\n".join([p.text for p in doc.paragraphs] +
                         [c.text for t in doc.tables for row in t.rows for c in row.cells])
        assert f"#{did}" in text and code in text
        assert day.isoformat() in text and (day + timedelta(days=30)).isoformat() in text   # 完成日、备份清除日
        assert "lead-y" in text and "证据 3" in text and "章节版本 4" in text
        assert "消息 0" not in text                                    # 0 不列
        assert REF not in text and "pm-x" not in text                  # 不含文号、发起人
    finally:
        for x in (pmc, ld, a):
            x.__exit__(None, None, None)
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.action == "project.deletion.export")).all()
    assert any(x.result == "allowed" and x.project_code == code for x in logs)
    assert any(x.result == "denied" for x in logs)
    assert all(REF not in (x.detail or "") for x in logs)


def test_manager_exports_own_project_deletion_records():
    """#1150 D18：项目经理可导出自己项目的删除记录；普通成员 403、非成员 404、不带项目 403。"""
    pm = create_user((CONSULTANT,))
    code = _project(pm[0])
    other = _project(create_user((CONSULTANT,))[0])
    day = clock.today() - timedelta(days=2)
    for c in (code, other):
        _deletion(c, status="done", due_by=day, confirmed_by="lead-z", confirmed_at=_done_at(day),
                  completed_at=_done_at(day), counts={"evidences": 1})
    member = create_user((CONSULTANT,), {code: "member"})
    pmc, mc = logged_in_client(app, pm), logged_in_client(app, member)
    try:
        r = pmc.get(f"/api/deletions/export?project={code}")
        assert r.status_code == 200, r.text
        doc = Document(io.BytesIO(r.content))
        text = "\n".join([c.text for t in doc.tables for row in t.rows for c in row.cells] +
                         [p.text for p in doc.paragraphs])
        assert code in text and other not in text and REF not in text
        assert pmc.get(f"/api/deletions/export?project={other}").status_code == 404     # 非成员看不到
        assert pmc.get("/api/deletions/export").status_code == 403                      # 全部只给负责人
        assert mc.get(f"/api/deletions/export?project={code}").status_code == 403       # 普通成员不能导出
    finally:
        for x in (pmc, mc):
            x.__exit__(None, None, None)
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.action == "project.deletion.export",
                                                 AuditLog.actor == pm[0])).all()
    assert any(x.result == "allowed" and x.project_code == code for x in logs)
    assert all(REF not in (x.detail or "") for x in logs)
