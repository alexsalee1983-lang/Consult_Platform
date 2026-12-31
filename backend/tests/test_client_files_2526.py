"""issue 2526：离线包按场次导出（总成 5.13.3 会前 ④、5.12.12）、给客户的文件统一外发登记（总成附录 C）。虚拟客户数据。"""
from __future__ import annotations

import inspect
import io
import json
import zipfile

import docx
import pytest
from sqlalchemy import select

from app.api import d4_midterm, facts, kickoff_pack, plan_d5d7, research, survey
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Meeting

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_onsite_research_1585 import _base, _mark, _session, proj  # noqa: F401


def _ledger(c, code: str) -> list[dict]:
    r = c.get(f"/api/projects/{code}/client-files")
    assert r.status_code == 200, r.text
    return r.json()["exports"]


def _audit(code: str, action: str) -> list[AuditLog]:
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == action)))


def test_session_pack_zip_word_and_excel_registered(proj):  # noqa: F811
    code, lead, _, _, lu, _ = proj
    s = _session(lead, code, lead=lu, start=False)
    _mark(lead, code, s["id"], "card", "CP-7")
    r = lead.get(f"{_base(code)}/sessions/{s['id']}/pack")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip" and r.headers["X-Export-Version"] == "1"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert any(n.endswith("提纲与观察表.docx") for n in names) and any(n.endswith("离线记录表.xlsx") for n in names)
    word = docx.Document(io.BytesIO(z.read(next(n for n in names if n.endswith(".docx")))))
    text = "\n".join(p.text for p in word.paragraphs) + "".join(c.text for t in word.tables for row in t.rows
                                                                 for c in row.cells)
    assert "本场先确认" in text and "观察表" in text and "CP-7" in text and "不构成测评或认证结论" in text
    e = _ledger(lead, code)[0]
    assert e["kind"] == "session_pack" and e["name"] == "场次离线包" and e["ref"] == str(s["id"])
    assert e["export_id"] == r.headers["X-Export-Id"] and e["size"] == len(r.content)
    logs = _audit(code, "research.session_pack")
    d = json.loads(logs[0].detail)
    assert len(logs) == 1 and d["session"] == s["id"] and d["size"] == len(r.content) and len(d["sha256"]) == 16
    assert "CP-7" not in logs[0].detail                       # 审计只记编号、大小、哈希
    r2 = lead.get(f"{_base(code)}/sessions/{s['id']}/pack")
    assert r2.headers["X-Export-Version"] == "2"


def test_session_pack_closed_session_409_and_other_project_404(proj):  # noqa: F811
    code, lead, _, _, lu, _ = proj
    s = _session(lead, code, lead=lu, start=False)
    with SessionLocal() as db:
        m = db.get(Meeting, s["id"])
        assert m is not None
        m.status = "done"
        db.commit()
    assert lead.get(f"{_base(code)}/sessions/{s['id']}/pack").status_code == 409
    assert lead.get(f"{_base(code)}/sessions/999999/pack").status_code == 404
    other = logged_in_client(app, create_user(("consultant",), {}))
    try:
        assert other.get(f"{_base(code)}/sessions/{s['id']}/pack").status_code == 404
    finally:
        other.__exit__(None, None, None)
    assert _ledger(lead, code) == []


def test_session_pack_strict_refused():
    code = _new_project("strict")
    lu = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, lu)
    try:
        s = _session(c, code, lead=lu[0], start=False)
        r = c.get(f"{_base(code)}/sessions/{s['id']}/pack")
        assert r.status_code == 422 and "严格保护" in r.json()["detail"]
        assert _ledger(c, code) == []
    finally:
        c.__exit__(None, None, None)


def test_offline_record_and_facts_registered(proj):  # noqa: F811
    code, lead, _, _, lu, _ = proj
    s = _session(lead, code, lead=lu, start=False)
    r = lead.get(f"{_base(code)}/sessions/{s['id']}/offline.xlsx")
    assert r.status_code == 200, r.text
    r2 = lead.get(f"/api/projects/{code}/facts/export.xlsx")
    assert r2.status_code == 200, r2.text
    by = {e["kind"]: e for e in _ledger(lead, code)}
    assert by["session_offline"]["ref"] == str(s["id"]) and by["session_offline"]["export_id"] == r.headers["X-Export-Id"]
    assert by["facts"]["size"] == len(r2.content)


# 其余对客导出需要整条交付链造数，这里核对接口都经 client_files.register 登记（附录 C）
@pytest.mark.parametrize(("fn", "kind"), [
    (survey.client_questionnaire, "questionnaire"), (survey.client_materials, "materials"),
    (survey.d3_confirm_export, "d3_confirm"), (facts.export_facts, "facts"),
    (research.offline_xlsx, "session_offline"), (research.session_pack, "session_pack"),
    (research.written_xlsx, "written_asks"), (d4_midterm.midterm_pptx, "midterm"),
    (plan_d5d7.review_pptx, "plan_review"), (kickoff_pack.export_all, "kickoff_pack"),
])
def test_client_exports_register(fn, kind):
    from app.project.client_files import KINDS
    assert kind in KINDS
    src = inspect.getsource(fn)
    assert "client_files.register(" in src and f'"{kind}"' in src
