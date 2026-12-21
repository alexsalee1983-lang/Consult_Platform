"""#1846（总成 5.13.5、附录 F.10 AC-p59-onsite-collect-11 余项）：书面追问表带隐藏编号导出、回填导入自动闭合追问；
签回件按隐藏编号 / 文件名自动识别去签字凭证登记。"""
from __future__ import annotations

import io
import json
from datetime import date

import docx
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ClientSignProof, Project, ResearchAsk
from app.project import client_docs

from .conftest import create_user, logged_in_client
from .test_acceptance_check_a119 import _card
from .test_deliverables import _new_project
from .test_onsite_research_1585 import _base, proj  # noqa: F401
from .test_research_offline_1789 import _fill


def _ask(code: str, n: int, target: int | None = None, status: str = "open") -> str:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        a = ResearchAsk(project_id=p.id, code=f"Z-{n:02d}", checkpoint=f"CP-{n}", dept="信息科技部", kind="evidence",
                        text=f"补漏洞扫描报告 {n}", origin="card", target_meeting_id=target, status=status)
        db.add(a)
        db.commit()
        return a.code


def _imp(c, code: str, name: str, data: bytes):
    return c.post(f"/api/projects/{code}/import", files={"file": (name, data, "application/octet-stream")})


def _apply(c, code: str, batch: str, name: str, data: bytes, accept: list[str], **form):
    return c.post(f"/api/projects/{code}/import/{batch}/apply", files={"file": (name, data, "application/octet-stream")},
                  data={"accept": json.dumps(accept), "reject": "[]", **form})


def _status(code: str) -> dict[str, tuple[str, str]]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return {a.code: (a.status, a.reason) for a in db.scalars(select(ResearchAsk).where(ResearchAsk.project_id == p.id))}


def test_written_ask_export_import_closes_asks(proj):  # noqa: F811
    """书面追问表导出带隐藏追问编号；回填后统一导入按编号对位，接受的各条写回后追问闭合。"""
    code, lead, *_ = proj
    z1, z2, z3, z4 = _ask(code, 1), _ask(code, 2), _ask(code, 3), _ask(code, 4)
    _ask(code, 5, target=999)                                    # 有后续场次的不进书面追问表
    r = lead.get(f"{_base(code)}/asks/written.xlsx")
    assert r.status_code == 200, r.text
    filled = _fill(r.content, {z1: ("已答复", "漏洞扫描报告 2026Q3.xlsx"), z2: ("不适用", ""), z3: ("后补", ""),
                               z4: ("每季度扫描一次", "")})
    out = _imp(lead, code, "书面追问表.xlsx", filled)
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["status"] == "matched" and body["type"] == "ask"
    by = {x["id"]: x for x in body["items"]}
    assert set(by) == {z1, z2, z3, z4} and by[z3]["status"] == "readonly"
    assert _status(code)[z1][0] == "open"                        # 识别不写库
    r = _apply(lead, code, body["batch"], "书面追问表.xlsx", filled, list(by))
    assert r.status_code == 200, r.text
    assert r.json()["closed"] == 2 and r.json()["dropped"] == 1
    st = _status(code)
    assert st[z1] == ("closed", "书面答复：漏洞扫描报告 2026Q3.xlsx") and st[z2][0] == "dropped"
    assert st[z3][0] == "open" and st[z4] == ("closed", "书面答复：每季度扫描一次")
    with SessionLocal() as db:                                   # 红线 4：审计不记答复原文
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action == "research.written_import")).all()
        assert logs and all("漏洞扫描报告" not in (x.detail or "") for x in logs)
    again = _imp(lead, code, "书面追问表.xlsx", filled).json()  # 再导一次：已闭合的只读
    assert all(x["status"] == "readonly" for x in again["items"])


def test_written_ask_refuses_strict_empty_and_foreign(proj):  # noqa: F811
    code, lead, *_ = proj
    assert lead.get(f"{_base(code)}/asks/written.xlsx").status_code == 409     # 没有书面追问
    z = _ask(code, 1)
    data = lead.get(f"{_base(code)}/asks/written.xlsx").content
    other = _new_project()
    c2 = logged_in_client(app, create_user(("consultant",), {other: "member"}))
    try:
        r = _imp(c2, other, "书面追问表.xlsx", _fill(data, {z: ("已答复", "")}))
        assert r.status_code == 422 and "不是本项目导出的" in r.json()["detail"]
    finally:
        c2.__exit__(None, None, None)
    strict = _new_project("strict")
    c3 = logged_in_client(app, create_user(("consultant",), {strict: "member"}))
    try:
        _ask(strict, 1)
        assert c3.get(f"{_base(strict)}/asks/written.xlsx").status_code == 422
    finally:
        c3.__exit__(None, None, None)


def _docx(text: str, ident: str = "") -> bytes:
    d = docx.Document()
    d.add_paragraph(text)
    d.core_properties.identifier = ident
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _proofs(code: str) -> list[ClientSignProof]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return list(db.scalars(select(ClientSignProof).where(ClientSignProof.project_id == p.id)))


def test_signback_by_hidden_mark_registers_proof(proj):  # noqa: F811
    """验收单导出件带签回件隐藏编号；签回后统一导入认出验收单，带签字日期登记到签字凭证（文件不保存）。"""
    code, lead, *_ = proj
    _card(code, deliverables="D1 范围确认单", acceptance="D1 经甲方签字")
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    try:
        exp = pm.get(f"/api/projects/{code}/acceptance-check/export")
        assert exp.status_code == 200, exp.text
    finally:
        pm.__exit__(None, None, None)
    ident = docx.Document(io.BytesIO(exp.content)).core_properties.identifier
    assert ident == client_docs.sign_mark("acceptance", code)
    signed = _docx("验收单 甲方签字：已签", ident)
    body = _imp(lead, code, "扫描件001.docx", signed).json()
    assert body["status"] == "matched" and body["type"] == "signback" and body["kind"] == "acceptance"
    assert [x["id"] for x in body["items"]] == ["proof"] and not _proofs(code)
    r = _apply(lead, code, body["batch"], "扫描件001.docx", signed, ["proof"], signed_on="2026-12-01", pages="2")
    assert r.status_code == 200, r.text
    ps = _proofs(code)
    assert len(ps) == 1 and ps[0].kind == "acceptance" and ps[0].signed_on == date(2026, 12, 1) and ps[0].pages == 2
    assert _apply(lead, code, body["batch"], "扫描件001.docx", signed, ["proof"]).status_code == 409   # 不重复登记


def test_signback_by_filename_and_manual_kind(proj):  # noqa: F811
    code, lead, *_ = proj
    img = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    body = _imp(lead, code, "范围确认单-签字页.png", img).json()
    assert body["type"] == "signback" and body["kind"] == "scope"
    assert _apply(lead, code, body["batch"], "范围确认单-签字页.png", img, ["proof"]).status_code == 200
    other = img + b"\x01"                                        # 文件名认不出 → 未对位，手选签回件并选类型
    body = _imp(lead, code, "IMG_0001.png", other).json()
    assert body["status"] == "unmatched" and "signback" in {t["type"] for t in body["types"]}
    assert _apply(lead, code, body["batch"], "IMG_0001.png", other, ["proof"]).status_code == 422
    r = _apply(lead, code, body["batch"], "IMG_0001.png", other, ["proof"], kind="acceptance")
    assert r.status_code == 200, r.text
    assert sorted(p.kind for p in _proofs(code)) == ["acceptance", "scope"]


def test_signback_foreign_mark_refused(proj):  # noqa: F811
    code, lead, *_ = proj
    data = _docx("验收单", client_docs.sign_mark("acceptance", "GRID-B"))
    r = _imp(lead, code, "验收单.docx", data)
    assert r.status_code == 422 and "不是本项目导出的" in r.json()["detail"]
