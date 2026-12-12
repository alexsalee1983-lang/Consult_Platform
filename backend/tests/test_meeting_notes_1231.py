"""issue 1231（#1228 A5）：会议模式“会上记录”——只在我方笔记本显示，不投屏、不算确认项。

会开着时项目成员可记；记录过机密级检测，审计只记长度；不进会上进度、不挡确认、不交 Agent 纪要预填、不能当确认项点选。
"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog
from app.project import meetings as mt

from .conftest import create_user, logged_in_client
from .test_meetings_a103 import _mark_rest, _open, proj  # noqa: F401


def _note(c, code: str, m: dict, text: str):
    return c.post(f"/api/projects/{code}/meetings/{m['id']}/notes", json={"text": text})


def test_note_added_while_open_and_not_counted(proj):  # noqa: F811
    code, member, pm = proj
    m = _open(member, code)
    r = _note(member, code, m, "风险部对数据分级归口有分歧，访谈时分别确认")
    assert r.status_code == 201, r.text
    n = r.json()
    assert n["category"] == mt.NOTE and n["result"] == "note" and n["category_name"] == "会上记录"
    assert _note(member, code, m, "  ").status_code == 422
    assert _note(member, code, m, "口令是 P@ssw0rd!2026 请勿外传").status_code == 422
    url = f"/api/projects/{code}/meetings/{m['id']}/items/{n['id']}"
    assert member.post(url, json={"result": "confirm"}).status_code == 404      # 记录不能当确认项点
    _mark_rest(member, code, m)
    pv = member.get(f"/api/projects/{code}/meetings/{m['id']}/preview").json()
    assert pv["unmarked"] == 0
    assert pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 200
    assert _note(member, code, m, "会后补记").status_code == 409                 # 已确认的会只能追加更正
    with SessionLocal() as db:
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "meeting.note", AuditLog.project_code == code)))
        assert logs and all("分级" not in (a.detail or "") for a in logs)


def test_note_kept_out_of_minutes_prompt():
    rows = [mt.MeetingItem(id=1, category="A", key="scope_org", label="组织范围", suggested="总行"),
            mt.MeetingItem(id=2, category=mt.NOTE, key=mt.NOTE_KEY, label="会上记录", value="内部记录")]
    msg = mt._message(rows, "纪要")
    assert "[1]" in msg and "[2]" not in msg and "内部记录" not in msg


def test_non_member_cannot_note(proj):  # noqa: F811
    code, member, _ = proj
    m = _open(member, code)
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert _note(other, code, m, "x").status_code == 404
