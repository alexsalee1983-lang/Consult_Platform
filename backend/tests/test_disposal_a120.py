"""六期 A120 ⑳ 数据处置与归档（app/project/disposal.py）：按授权台账列客户资料类别、数量与处置方式，
项目经理二次确认处置清单，导出《数据处置确认书》Word，客户签收上传 → 结项关口 2 / 2 → 项目归档。"""
from __future__ import annotations

import io
import docx
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import AuditLog, Evidence, Project

from .conftest import create_user, logged_in_client
from .test_client_docs import _docx, _proof
from .test_runs import _new_project


def _client(code: str, role: str):
    user = create_user(("consultant",), {code: role})
    return logged_in_client(app, user)


@pytest.fixture()
def pm():
    code = _new_project()
    c = _client(code, "manager")
    yield code, c
    c.__exit__(None, None, None)


def _add_evidence(code: str, n: int = 2) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        base = len(list(db.scalars(select(Evidence.id).where(Evidence.project_id == p.id))))
        for i in range(base, base + n):
            db.add(Evidence(project_id=p.id, code=f"I-{i + 1:02d}", kind="interview", seq=i + 1,
                            title=f"制度文件 {i}", content="虚拟内容", created_by="tester"))
        p.deliverables[0].status = "signed"
        db.commit()


def _audit(code: str, action: str) -> list[AuditLog]:
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == action)
                               .order_by(AuditLog.id)))


def test_inventory_lists_categories_counts_and_methods(pm):
    code, c = pm
    _add_evidence(code)
    r = c.get(f"/api/projects/{code}/disposal")
    assert r.status_code == 200, r.text
    body = r.json()
    items = {x["key"]: x for x in body["items"]}
    assert items["evidences"]["count"] == 2 and items["evidences"]["method"] == "delete"
    assert items["signed_deliverables"]["count"] == 1 and items["signed_deliverables"]["method"] == "archive"
    assert items["audit"]["method"] == "retain" and "不含" in items["audit"]["method_name"]
    assert "onsite" not in items                                      # 标准档没有现场资料一行
    assert body["retention"]["retention_months"] == 6
    assert body["confirmed"] is None and body["gate"]["done"] == 0 and body["archived"] is False
    assert isinstance(body["ledger"], list)


def test_strict_tier_lists_onsite_materials():
    code = _new_project("strict")
    with _client(code, "manager") as c:
        items = {x["key"]: x for x in c.get(f"/api/projects/{code}/disposal").json()["items"]}
    assert items["onsite"]["method"] == "onsite" and items["onsite"]["count"] is None


def test_confirm_needs_manager_and_second_confirmation(pm):
    code, c = pm
    with _client(code, "member") as other:
        r = other.post(f"/api/projects/{code}/disposal/confirm", json={"delete_confirmed": True, "project_code": code})
        assert r.status_code == 403
    r = c.post(f"/api/projects/{code}/disposal/confirm", json={"delete_confirmed": False, "project_code": code})
    assert r.status_code == 422 and "删除" in r.json()["detail"]
    r = c.post(f"/api/projects/{code}/disposal/confirm", json={"delete_confirmed": True, "project_code": "BANK-X"})
    assert r.status_code == 422 and "代号" in r.json()["detail"]
    r = c.post(f"/api/projects/{code}/disposal/confirm", json={"delete_confirmed": True, "project_code": code})
    assert r.status_code == 200, r.text
    assert r.json()["confirmed"]["by"] and r.json()["confirmed"]["valid"] is True
    rows = _audit(code, "disposal.confirm")
    assert rows[-1].result == "allowed" and "制度文件" not in (rows[-1].detail or "")


def test_list_change_invalidates_confirmation(pm):
    code, c = pm
    assert c.post(f"/api/projects/{code}/disposal/confirm",
                  json={"delete_confirmed": True, "project_code": code}).status_code == 200
    _add_evidence(code, 1)
    body = c.get(f"/api/projects/{code}/disposal").json()
    assert body["confirmed"]["valid"] is False                        # 清单变了要重新确认
    assert c.get(f"/api/projects/{code}/disposal/export").status_code == 409


def test_export_word_then_signed_receipt_archives(pm):
    code, c = pm
    _add_evidence(code)
    assert c.get(f"/api/projects/{code}/disposal/export").status_code == 409     # 未确认不导出
    r = _proof(c, code, _docx("数据处置确认书 甲方签收 盖章"), kind="disposal")
    assert r.status_code == 409                                                  # 未确认不收签收件
    assert c.post(f"/api/projects/{code}/disposal/confirm",
                  json={"delete_confirmed": True, "project_code": code}).status_code == 200
    r = c.get(f"/api/projects/{code}/disposal/export")
    assert r.status_code == 200, r.text
    text = "\n".join(p.text for p in docx.Document(io.BytesIO(r.content)).paragraphs)
    table = "\n".join(cell.text for t in docx.Document(io.BytesIO(r.content)).tables for row in t.rows
                      for cell in row.cells)
    assert "数据处置确认书" in text and "签字" in text and "制度文件" not in text + table
    assert "证据" in table and "按合同归档" in table and "测评结论" not in text
    assert _audit(code, "disposal.export")[-1].result == "allowed"

    assert _proof(c, code, _docx("数据处置确认书 甲方签收 盖章"), kind="disposal").status_code == 201
    body = c.get(f"/api/projects/{code}/disposal").json()
    assert body["gate"]["disposal_signed"] is True and body["gate"]["done"] == 1 and body["archived"] is False
    assert _proof(c, code, _docx("验收单 甲方签字"), kind="acceptance").status_code == 201
    body = c.get(f"/api/projects/{code}/disposal").json()
    assert body["gate"] == {"done": 2, "total": 2, "acceptance_signed": True, "disposal_signed": True}
    assert body["archived"] is True and body["archived_at"]
    assert len(_audit(code, "project.archive")) == 1


def test_non_member_gets_404():
    code = _new_project()
    other = _new_project()
    with _client(other, "manager") as c:
        assert c.get(f"/api/projects/{code}/disposal").status_code == 404
        assert c.get(f"/api/projects/{code}/disposal/export").status_code == 404
        assert c.post(f"/api/projects/{code}/disposal/confirm",
                      json={"delete_confirmed": True, "project_code": code}).status_code == 404


def test_deleted_project_cannot_confirm(pm):
    code, c = pm
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.deleted_at = utcnow()
        db.commit()
    r = c.post(f"/api/projects/{code}/disposal/confirm", json={"delete_confirmed": True, "project_code": code})
    assert r.status_code in (404, 409)
