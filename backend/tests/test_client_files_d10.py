"""六期 D10（#1160）：对客文件统一经共享工作台（总成 5.7 第 5 条）。

周报、访谈日程、变更单、数据处置确认书、验收单、离线确认表：导出即自动登记（文件、版本、哈希、操作人、时间），
同一个工作台可导入离线修改与客户批注（只出对照，不落库）；登记和审计不记原文。虚拟客户数据。
"""
from __future__ import annotations

import io
import json

import docx
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog

from .conftest import create_user, logged_in_client
from .test_closeout import _card
from .test_runs import _new_project

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture()
def pm():
    code = _new_project()
    c = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    yield code, c
    c.__exit__(None, None, None)


def _docx(paras: list[str], comments: tuple[str, ...] = ()) -> bytes:
    d = docx.Document()
    for t in paras:
        d.add_paragraph(t)
    for i, t in enumerate(comments):
        p = d.paragraphs[min(i, len(d.paragraphs) - 1)]
        d.add_comment(p.runs, text=t, author="客户", initials="KH")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _ledger(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}/client-files")
    assert r.status_code == 200, r.text
    return r.json()


def test_kinds_cover_all_client_files(pm):
    code, c = pm
    body = _ledger(c, code)
    names = {k["kind"]: k["name"] for k in body["kinds"]}
    assert set(names) == {"weekly", "interview", "schedule", "change_order", "disposal", "acceptance", "offline", "deletion",
                          "docs_table", "client_meetings",   # issue 2048
                          "questionnaire", "materials", "d3_confirm", "facts", "session_offline", "session_pack",
                          "written_asks", "midterm", "plan_review", "kickoff_pack"}   # issue 2526
    assert body["exports"] == []


def test_export_registers_version_and_hash(pm):
    code, c = pm
    text = f"{code} 项目周报\n本周\n- 完成访谈 3 场（虚拟）"
    r1 = c.post(f"/api/projects/{code}/pm/weekly-report/export", json={"text": text})
    assert r1.status_code == 200, r1.text
    assert r1.headers["X-Export-Version"] == "1" and r1.headers["X-Export-Id"]
    r2 = c.post(f"/api/projects/{code}/pm/weekly-report/export", json={"text": text + "\n- 补充一条"})
    assert r2.headers["X-Export-Version"] == "2"
    exports = _ledger(c, code)["exports"]
    assert [e["version"] for e in exports] == [2, 1]                 # 新的在前
    e = exports[0]
    assert e["kind"] == "weekly" and e["name"] == "周报" and e["export_id"] == r2.headers["X-Export-Id"]
    assert len(e["sha256"]) == 16 and e["size"] == len(r2.content) and e["actor"] and e["at"]
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action == "client_file.export")).all()
    assert len(logs) == 2 and all("完成访谈" not in x.detail for x in logs)   # 登记不记原文


def test_acceptance_export_registered_and_unchanged_import(pm):
    code, c = pm
    _card(code, deliverables="D1 范围确认单", acceptance="D1 经甲方签字")
    r = c.get(f"/api/projects/{code}/acceptance-check/export")
    assert r.status_code == 200 and r.headers["X-Export-Version"] == "1"
    assert _ledger(c, code)["exports"][0]["kind"] == "acceptance"
    # 原样传回：与当前版本无差异
    x = c.post(f"/api/projects/{code}/client-files/acceptance/import", files={"file": ("a.docx", r.content, DOCX)})
    assert x.status_code == 200, x.text
    assert x.json()["added"] == [] and x.json()["removed"] == [] and x.json()["comments"] == []


def test_import_offline_edits_and_comments(pm):
    code, c = pm
    base = f"{code} 项目周报\n本周完成访谈 3 场\n下周计划：现场核查"
    data = _docx([f"{code} 项目周报", "本周完成访谈 4 场", "下周计划：现场核查"], ("访谈场次请再核对",))
    r = c.post(f"/api/projects/{code}/client-files/weekly/import", data={"base": base},
               files={"file": ("w.docx", data, DOCX)})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["added"] == ["本周完成访谈 4 场"] and b["removed"] == ["本周完成访谈 3 场"]
    assert [x["text"] for x in b["comments"]] == ["访谈场次请再核对"]
    assert "本周完成访谈 4 场" in b["text"]                         # 周报可“采用离线稿”回到在线编辑
    # 六期 issue 1231（54-v4 MD.diff）：按顺序给出相同段与改动处，前端逐条采纳 / 不采纳后合并为新版本
    assert b["hunks"] == [{"same": [f"{code} 项目周报"]},
                          {"removed": ["本周完成访谈 3 场"], "added": ["本周完成访谈 4 场"]},
                          {"same": ["下周计划：现场核查"]}]
    with SessionLocal() as db:
        log = db.scalar(select(AuditLog).where(AuditLog.project_code == code,
                                               AuditLog.action == "client_file.import"))
    d = json.loads(log.detail)
    assert d["kind"] == "weekly" and d["added"] == 1 and d["removed"] == 1 and d["comments"] == 1
    assert "访谈" not in log.detail                                  # 审计不记原文


def test_import_guard_blocks_secret(pm):
    code, c = pm
    data = _docx(["周报", "数据库口令 password=Xk9#mQ2$vL7!pR4z"])
    r = c.post(f"/api/projects/{code}/client-files/weekly/import", data={"base": "周报"},
               files={"file": ("w.docx", data, DOCX)})
    assert r.status_code == 422
    with SessionLocal() as db:
        log = db.scalar(select(AuditLog).where(AuditLog.project_code == code,
                                               AuditLog.action == "client_file.import"))
    assert log.result == "blocked" and "Xk9" not in log.detail


def test_import_rejects_unknown_kind_offline_and_bad_file(pm):
    code, c = pm
    f = {"file": ("w.docx", _docx(["x"]), DOCX)}
    assert c.post(f"/api/projects/{code}/client-files/nope/import", files=f).status_code == 404
    r = c.post(f"/api/projects/{code}/client-files/offline/import", files=f)
    assert r.status_code == 422 and "导入回填表" in r.json()["detail"]
    bad = c.post(f"/api/projects/{code}/client-files/weekly/import", files={"file": ("w.docx", b"not a docx", DOCX)})
    assert bad.status_code == 422
    assert c.post(f"/api/projects/{code}/client-files/weekly/import").status_code == 422


def test_non_member_404():
    code = _new_project()
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{code}/client-files").status_code == 404
    r = other.post(f"/api/projects/{code}/client-files/weekly/import",
                   files={"file": ("w.docx", _docx(["x"]), DOCX)})
    assert r.status_code == 404
