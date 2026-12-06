"""六期 A119 ⑲ 验收对照（app/project/acceptance_check.py）：合同交付件与验收标准逐条对照平台证据、导出验收单 Word、
签字验收单上传后结项关口 1 / 2。"""
from __future__ import annotations

import io
from datetime import date

import docx
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Project

from .conftest import create_user, logged_in_client
from .test_closeout import _card
from .test_client_docs import _proof
from .test_runs import _new_project


@pytest.fixture()
def pm():
    code = _new_project()
    user = create_user(("consultant",), {code: "manager"})
    c = logged_in_client(app, user)
    yield code, c
    c.__exit__(None, None, None)


def _sign(code: str, dcode: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        next(d for d in p.deliverables if d.code == dcode).status = "signed"
        db.commit()


def _signed_page() -> bytes:
    d = docx.Document()
    d.add_paragraph("验收单 甲方签字 盖章")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_acceptance_table_marks_missing_evidence(pm):
    code, c = pm
    _card(code, deliverables="D1 范围确认单；D2 调研计划\n培训 1 次", acceptance="1. D1 经甲方签字；2. 培训完成并签到")
    r = c.get(f"/api/projects/{code}/acceptance-check")
    assert r.status_code == 200, r.text
    body = r.json()
    rows = body["deliverables"]
    assert [x["text"] for x in rows] == ["D1 范围确认单", "D2 调研计划", "培训 1 次"]
    assert rows[0]["platform"] == ["D1"] and rows[0]["ok"] is False and "定稿签字" in "".join(rows[0]["missing"])
    assert rows[2]["platform"] == [] and rows[2]["pm_task"] is True and rows[2]["ok"] is False
    assert [x["text"] for x in body["criteria"]] == ["D1 经甲方签字", "培训完成并签到"]
    assert body["missing"] >= 4
    assert body["gate"] == {"done": 0, "total": 2, "acceptance_signed": False, "disposal_signed": False}

    _sign(code, "D1")
    # 项目管理任务（无平台交付件）由项目经理逐条登记，复用 A79 勾选接口
    r = c.post(f"/api/projects/{code}/closeout/acceptance", json={"item": rows[2]["key"], "checked": True})
    assert r.status_code == 200, r.text
    body = c.get(f"/api/projects/{code}/acceptance-check").json()
    assert body["deliverables"][0]["ok"] is True and body["deliverables"][2]["ok"] is True
    assert "D1" in body["criteria"][0]["platform"] and body["criteria"][0]["ok"] is False   # 标准仍须逐条确认


def test_acceptance_docx_and_gate(pm):
    code, c = pm
    _card(code, deliverables="D1 范围确认单", acceptance="D1 经甲方签字")
    r = c.get(f"/api/projects/{code}/acceptance-check/export")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    doc = docx.Document(io.BytesIO(r.content))
    text = "\n".join(p.text for p in doc.paragraphs)
    cells = "\n".join(cell.text for t in doc.tables for row in t.rows for cell in row.cells)
    assert "验收单" in text and "D1 范围确认单" in cells and "缺" in cells
    assert not any(w in text + cells for w in ("测评结论", "认证结论", "合格"))      # 资质边界
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                              AuditLog.action == "acceptance.export")).all()
    assert len(a) == 1 and "甲方" not in a[0].detail

    assert _proof(c, code, _signed_page(), signed_on=date.today().isoformat()).status_code == 201
    gate = c.get(f"/api/projects/{code}/acceptance-check").json()["gate"]
    assert gate == {"done": 1, "total": 2, "acceptance_signed": True, "disposal_signed": False}


def test_acceptance_check_member_only():
    code = _new_project()
    other = logged_in_client(app, create_user(("consultant",), {}))
    try:
        assert other.get(f"/api/projects/{code}/acceptance-check").status_code == 404
        assert other.get(f"/api/projects/{code}/acceptance-check/export").status_code == 404
    finally:
        other.__exit__(None, None, None)
