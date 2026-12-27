"""issue 1789（总成附录 F.10 AC-p59-onsite-06）：离线记录表回收页签导入后场次变待收尾、收尾三块预填。"""
from __future__ import annotations

import json

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Meeting
from app.project import client_excel as ce
from app.project.selfeval import read_sheets

from .test_client_excel import _resave
from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_onsite_research_1585 import _base, _mark, _session, proj  # noqa: F401


def _export(c, code: str, mid: int, status: int = 200) -> bytes:
    r = c.get(f"{_base(code)}/sessions/{mid}/offline.xlsx")
    assert r.status_code == status, r.text
    return r.content


def _fill(data: bytes, rows: dict[str, tuple[str, str]], added: list[tuple[str, str]] = ()) -> bytes:
    """按隐藏编号填回答、备注（模拟现场手填后另存）；added 在速记页末尾加无编号行。"""
    edited = []
    for name, sheet in read_sheets(data):
        sheet = [list(x) for x in sheet]
        for row in sheet[ce.FIRST_ROW:]:
            row += [""] * (7 - len(row))
            if row[0] in rows:
                row[ce.ANS_COL], row[ce.NOTE_COL] = rows[row[0]]
        if name == "速记":
            sheet += [["", "", "补记", "", "", v, note] for v, note in added]
        edited.append((name, sheet))
    return _resave(edited)


def _imp(c, code: str, data: bytes):
    return c.post(f"/api/projects/{code}/import", files={"file": ("场次记录.xlsx", data, "application/octet-stream")})


def _apply(c, code: str, batch: str, data: bytes, accept: list[str], reject: list[str] | None = None):
    return c.post(f"/api/projects/{code}/import/{batch}/apply",
                  files={"file": ("场次记录.xlsx", data, "application/octet-stream")},
                  data={"accept": json.dumps(accept), "reject": json.dumps(reject or [])})


def test_ac_p59_onsite_06_import_sets_wrap_pending_and_prefills(proj):  # noqa: F811
    """AC-p59-onsite-06：离线记录表已填 → 回收页签导入后场次变“待收尾”，收尾三块（应收 / 没问完 / 要点提示）预填。"""
    code, lead, _, _, lu, _ = proj
    s = _session(lead, code, lead=lu, start=False)               # 会前预置 3 张题卡，现场不联网
    cards = [_mark(lead, code, s["id"], "card", cp) for cp in ("CP-1", "CP-2", "CP-3")]
    data = _export(lead, code, s["id"])
    filled = _fill(data, {f"C-{cards[0]['id']}": ("需补证", ""), f"C-{cards[1]['id']}": ("证实", ""),
                          "N-01": ("证据线索", "漏洞扫描报告 2026Q3.xlsx"), "N-02": ("现状事实", "每季度做一次漏洞扫描"),
                          "N-03": ("乱写", "认不出")},
                   added=[("疑似差距", "整改闭环没有复测记录")])
    r = _imp(lead, code, filled)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "matched" and out["type"] == "interview" and out["session"] == s["id"]
    by = {x["id"]: x for x in out["items"]}
    assert by["N-03"]["status"] == "readonly" and by["A-01"]["new"].startswith("疑似差距")
    with SessionLocal() as db:
        assert db.get(Meeting, s["id"]).status == "planned"      # 识别不写库
    acc = [x["id"] for x in out["items"]]
    r = _apply(lead, code, out["batch"], filled, acc, reject=[f"C-{cards[1]['id']}"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "wrap_pending" and r.json()["notes"] == 3 and r.json()["marks"] == 1
    sess = lead.get(f"{_base(code)}/sessions/{s['id']}").json()
    assert sess["status"] == "wrap_pending"
    assert {i["text"] for i in sess["items"] if i["kind"] == "note"} == {"漏洞扫描报告 2026Q3.xlsx", "每季度做一次漏洞扫描",
                                                                       "整改闭环没有复测记录"}
    pv = lead.get(f"{_base(code)}/sessions/{s['id']}/wrap").json()
    assert {x["name"] for x in pv["receivables"]} == {"漏洞扫描报告 2026Q3.xlsx", "补证：题卡 CP-1"}
    assert {x["checkpoint"] for x in pv["unasked"]} == {"CP-2", "CP-3"}      # 拒绝的那张仍算没问完
    assert pv["points_hint"].startswith("速记 2 条")
    with SessionLocal() as db:                                    # 审计不记原文
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action.in_(("research.offline_import", "project.import")))).all()
        assert logs and all("漏洞扫描" not in (a.detail or "") for a in logs)


def test_guard_blocks_and_wrapped_session_refused(proj):  # noqa: F811
    code, lead, _, _, lu, _ = proj
    s = _session(lead, code, lead=lu)
    data = _export(lead, code, s["id"])
    bad = _fill(data, {"N-01": ("现状事实", "管理口令 password=Abc12345!")})
    r = _imp(lead, code, bad)
    assert r.status_code == 422
    with SessionLocal() as db:
        assert db.get(Meeting, s["id"]).status == "live"
    ok = _fill(data, {"N-01": ("现状事实", "有资产台账")})
    out = _imp(lead, code, ok).json()
    assert _apply(lead, code, out["batch"], ok, ["N-01"]).status_code == 200
    assert lead.post(f"{_base(code)}/sessions/{s['id']}/wrap", json={}).status_code == 200
    assert _imp(lead, code, ok).status_code == 409                # 已收尾：只能追加更正
    _export(lead, code, s["id"], status=409)


def test_foreign_project_and_strict_refused(proj):  # noqa: F811
    code, lead, *_ = proj
    s = _session(lead, code)
    data = _export(lead, code, s["id"])
    other = _new_project()
    oc = logged_in_client(app, create_user(("consultant",), {other: "member"}))
    try:
        assert _imp(oc, other, data).status_code == 422
    finally:
        oc.__exit__(None, None, None)
    strict = _new_project("strict")
    sc = logged_in_client(app, create_user(("consultant",), {strict: "member"}))
    try:
        ss = _session(sc, strict)
        _export(sc, strict, ss["id"], status=422)
    finally:
        sc.__exit__(None, None, None)


def test_observe_session_marks_written(proj):  # noqa: F811
    code, lead, _, _, lu, _ = proj
    s = _session(lead, code, kind="observe", lead=lu)
    o = _mark(lead, code, s["id"], "obs", "CP-9")
    data = _export(lead, code, s["id"])
    filled = _fill(data, {f"O-{o['id']}": ("不符", "")})
    r = _imp(lead, code, filled)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["type"] == "observation" and [x["id"] for x in out["items"]] == [f"O-{o['id']}"]
    r = _apply(lead, code, out["batch"], filled, [f"O-{o['id']}"])
    assert r.status_code == 200 and r.json()["status"] == "wrap_pending"
    items = lead.get(f"{_base(code)}/sessions/{s['id']}").json()["items"]
    assert next(i for i in items if i["kind"] == "obs")["key"] == "fails"
