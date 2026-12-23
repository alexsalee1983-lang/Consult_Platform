"""issue 2048（六期 v10 对齐，交付管理 A-6-3）：交付件逐份起草 / 复核 / 签署人、逐份所用模板与版本、
交付件总表与客户会议表导出（xlsx，隐藏编号，自动登记）。规则在 app/project/docs_export.py。只用虚拟数据。"""
import io
import zipfile

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog
from app.project.selfeval import read_sheets

from .test_deliverables import _base, _new_project
from .test_doc_templates import _c, mem  # noqa: F401  （mem 是夹具）
from .test_template_rebase import _publish, _setup

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _project():
    code = _new_project()
    pm = _c(("consultant",), {code: "manager"})
    member = _c(("consultant",), {code: "member"})
    pm.username = pm.get("/api/auth/me").json()["username"]
    pm.put(f"{_base(code)}/outline", json={"titles": ["现状"]})
    pm.put(f"{_base(code)}/sections/1", json={"body": "SOC 现有 6 人（虚拟）。[推断]", "note": "初稿"})
    return code, pm, member


def test_deliverables_carry_people():
    code, pm, member = _project()
    r = member.get(f"/api/projects/{code}")
    assert r.status_code == 200, r.text
    ds = {d["code"]: d for d in r.json()["deliverables"]}
    d4 = ds["D4"]
    assert d4["drafter"] == pm.username             # 顾问手写：起草 = 本人
    assert d4["reviewer"] == ""                     # 还没人复核：前端按项目角色推
    assert d4["signer"] == pm.username              # 未签：签署人 = 本项目项目经理
    assert ds["D1"]["drafter"] == ""                # 没有正文的件不填起草


def test_template_updates_lists_all():
    code, pm, member = _project()
    body = member.get(f"/api/projects/{code}/templates/updates").json()
    assert {x["code"] for x in body["all"]} >= {"D1", "D4"}
    assert all(set(x) >= {"code", "title", "template", "used"} for x in body["all"])


@pytest.mark.usefixtures("mem")
def test_template_updates_all_with_company_version():
    km, lead, code, pm, member = _setup()
    v1 = _publish(km, lead)
    assert pm.get(f"{_base(code)}/export").status_code == 200
    v2 = _publish(km, lead, body_extra="差距分析")
    rows = {x["code"]: x for x in member.get(f"/api/projects/{code}/templates/updates").json()["all"]}
    assert rows["D4"]["used"] == v1 and rows["D4"]["template"] == f"公司模板 v{v1}"
    assert rows["D1"]["used"] is None and rows["D1"]["template"] == f"公司模板 v{v2}"   # 未导出过：生成时用生效版


def _sheets(data: bytes) -> dict[str, list[list[str]]]:
    return dict(read_sheets(data))


def _hidden(data: bytes) -> tuple[bool, bool]:
    """(第一张表 A 列隐藏, “_编号”表隐藏)。"""
    z = zipfile.ZipFile(io.BytesIO(data))
    sheet1 = z.read("xl/worksheets/sheet1.xml").decode()
    book = z.read("xl/workbook.xml").decode()
    col_a = any('min="1"' in c and 'hidden="1"' in c for c in sheet1.split("<col ")[1:])
    meta = any("_编号" in s and 'state="hidden"' in s for s in book.split("<sheet ")[1:])
    return col_a, meta


def test_export_docs_table_hidden_code_and_ledger():
    code, pm, member = _project()
    r = member.post(f"/api/projects/{code}/docs/export")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == XLSX and r.headers["X-Export-Id"]
    assert _hidden(r.content) == (True, True)
    sheets = _sheets(r.content)
    rows = next(iter(sheets.values()))
    by_code = {x[0]: x for x in rows[1:] if x}
    assert {"D1", "D4"} <= set(by_code)
    assert pm.username in by_code["D4"]
    assert "SOC 现有" not in str(sheets)                                  # 不出正文
    assert sheets["_编号"][1][:2] == [code, "docs_table"]
    led = member.get(f"/api/projects/{code}/client-files").json()
    assert any(x["kind"] == "docs_table" for x in led["exports"])


def test_export_client_meetings_registers_sent():
    code, pm, member = _project()
    r = pm.post(f"/api/projects/{code}/client-meetings/export")
    assert r.status_code == 200, r.text
    assert _hidden(r.content) == (True, True)
    rows = next(iter(_sheets(r.content).values()))
    assert "启动会" in [x[2] for x in rows[1:] if len(x) > 2]
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "client_file.export", AuditLog.project_code == code)
                       .order_by(AuditLog.id.desc())).first()
        assert '"kind": "client_meetings"' in a.detail


@pytest.mark.parametrize("path", ["docs/export", "client-meetings/export"])
def test_export_non_member_404(path):
    code, _, _ = _project()
    other = _c(("consultant",))
    assert other.post(f"/api/projects/{code}/{path}").status_code == 404


def test_book_formula_like_text_stays_string():
    """#2056：以 = + - @ 开头的显示名导出后仍是字符串，不是公式。"""
    from app.project.docs_export import _book

    data = _book(["编码", "名"], [["D1", "=1+1"], ["D2", "@SUM(A1)"]], "表", "P", "k")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in sheet
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert "=1+1" in z.read("xl/sharedStrings.xml").decode()
