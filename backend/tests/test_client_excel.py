"""六期 A107：交给客户的 Excel 版式（问卷与资料清单同一套）与按隐藏编号导回（app/project/client_excel.py）。

验收：虚拟客户 BANK-A 的问卷导出 → 客户改题面、删一行、加一行（另存后行号和顺序都变）→ 导回逐题对上；
导回内容先过 guard，机密级整份拒收。资料清单同一版式，编号取产品配置 id。"""
import io
import re
import secrets
import zipfile

import pytest
import xlsxwriter
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Project
from app.project import client_excel as ce
from app.project import survey
from app.project.selfeval import read_sheets

from .conftest import create_user, logged_in_client, survey_pack

TAG = "".join(secrets.choice("ABCDEFGHJKMNP") for _ in range(4))
Q1, Q2, Q3, QO = (f"SOC-X{TAG}-00{i}" for i in range(1, 5))
OPTS = [{"key": "A", "text": "没有分级表"}, {"key": "B", "text": "有分级表且工单计时"}]
BANK = [
    {"id": Q1, "product": "SOC", "control_ids": ["SOC.PRC.01"], "kind": "closed", "stem": "告警是否分级？", "options": OPTS},
    {"id": Q2, "product": "SOC", "control_ids": ["SOC.PRC.02"], "kind": "closed", "stem": "升级是否计时？", "options": OPTS},
    {"id": Q3, "product": "SOC", "control_ids": ["SOC.ORG.01"], "kind": "closed", "stem": "交接是否有记录？", "options": OPTS},
    {"id": QO, "product": "SOC", "control_ids": ["SOC.ORG.02"], "kind": "open", "stem": "值班交接的主要痛点？"},
]


@pytest.fixture(scope="module", autouse=True)
def _bank():
    with SessionLocal() as db:
        survey.import_bank(db, BANK)


def _project(service: str = "SOC 运营体系设计") -> str:
    code = f"BANK-A-{secrets.token_hex(2).upper()}"          # 虚拟客户 BANK-A 的项目
    with SessionLocal() as db:
        db.add(Project(code=code, service=service, industry="银行", tier="standard"))
        db.commit()
    return code


def _xml(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return "".join(z.read(n).decode("utf-8", "ignore") for n in z.namelist() if n.endswith(".xml"))


def _resave(sheets: list[tuple[str, list[list[str]]]], hide_meta: bool = True) -> bytes:
    """模拟客户在 Excel 里编辑后另存：按读出的内容原样重写（隐藏列、隐藏表照旧在）。"""
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    for name, rows in sheets:
        ws = wb.add_worksheet(name)
        for r, row in enumerate(rows):
            ws.write_row(r, 0, row)
        if name == ce.META and hide_meta:
            ws.hide()
    wb.close()
    return buf.getvalue()


def _items(code: str, pack: str) -> list[ce.Item]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        k = next(x for x in survey.list_packs(db, p) if x.code == pack)
        return ce.questionnaire_items(survey.pack_payload(db, p, k)["questions"])


def test_bank_a_questionnaire_export_edit_and_read_back_by_hidden_code():
    code = _project()
    c = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    pack = survey_pack(code)["code"]
    r = c.get(f"/api/projects/{code}/survey/packs/{pack}/client.xlsx")
    assert r.status_code == 200, r.text
    assert "spreadsheetml" in r.headers["content-type"]
    xml = _xml(r.content)
    # 版式：封面与填写说明、进度页、分领域页、隐藏编号列、下拉、必填黄色、红线提示、隐藏的编号表
    sheets = read_sheets(r.content)
    names = [n for n, _ in sheets]
    assert names[:2] == [ce.COVER, ce.PROGRESS] and names[-1] == ce.META
    assert {"PRC", "ORG"} <= set(names)
    assert 'hidden="1"' in xml and 'state="hidden"' in xml
    assert "<dataValidation" in xml and "COUNTIFS" in xml
    assert "FFF2CC" in xml.upper()
    assert "口令、密钥、IP 规划" in xml and "个人信息" in xml
    prc = dict(sheets)["PRC"]
    ours = [row[0] for row in prc[3:] if TAG in row[0]]            # 全量跑时包里可能有别的测试导入的题
    assert prc[2] == ce.HEAD and ours == [Q1, Q2]

    # 客户编辑：改 Q1 题面并作答，删掉 Q2 行，ORG 页加一行，Q3 答“B：…”原文；另存时把 ORG 页挪到 PRC 前面
    edited = []
    for name, rows in sheets:
        rows = [list(x) for x in rows]
        if name == "PRC":
            for row in rows[3:]:
                row += [""] * (7 - len(row))
                if row[0] == Q1:
                    row[ce.TEXT_COL], row[ce.ANS_COL] = "告警是否按影响分级？", "b"
            rows = [row for row in rows if not row or row[0] != Q2]
        if name == "ORG":
            for row in rows[3:]:
                row += [""] * (7 - len(row))
                if row[0] == Q3:
                    row[ce.ANS_COL], row[ce.NOTE_COL] = "B：有分级表且工单计时", "去年才建"
            rows.append(["", "9", "夜班是否双人值守？", "", "", "是", ""])
        edited.append((name, rows))
    edited.sort(key=lambda s: s[0] != "ORG")
    back = ce.read_back(_resave(edited), _items(code, pack))
    got = {a["code"]: a for a in back.answers}
    assert back.kind == "questionnaire" and back.pack == pack
    assert got[Q1]["key"] == "B" and got[Q1]["text_changed"] and got[Q1]["text"] == "告警是否按影响分级？"
    assert got[Q3]["key"] == "B" and got[Q3]["note"] == "去年才建" and not got[Q3]["text_changed"]
    assert Q2 in back.missing and Q1 not in back.missing and Q3 not in back.missing
    assert [(a["sheet"], a["text"], a["value"]) for a in back.added] == [("ORG", "夜班是否双人值守？", "是")]
    assert back.duplicate == []
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.action == "survey.client_excel",
                                                AuditLog.project_code == code)).all()
    assert log and "告警是否分级" not in str([x.detail for x in log])


def test_read_back_guard_rejects_and_duplicates_listed():
    items = [ce.Item("Q-1", "D", "制度是否发布？", ["A", "B"]), ce.Item("Q-2", "D", "是否定期评审？", ["A", "B"])]
    data = ce.build("questionnaire", "P-01", "BANK-A", items)
    sheets = [(n, [list(x) for x in rows]) for n, rows in read_sheets(data)]
    d = dict(sheets)["D"]
    d[3] += [""] * 7
    d[3][ce.ANS_COL] = "A"
    d.append(list(d[3]))                                   # 客户复制了一行
    back = ce.read_back(_resave(sheets), items)
    assert back.duplicate == ["Q-1"] and back.missing == []                 # Q-2 行还在，只是没答
    assert [(a["code"], a["key"]) for a in back.answers] == [("Q-1", "A"), ("Q-2", "")]
    d[3][ce.NOTE_COL] = "管理口令 Admin@2026!xyz，核心交换机 10.12.0.1/16"
    with pytest.raises(ce.ClientExcelError) as e:
        ce.read_back(_resave(sheets), items)
    assert e.value.status == 422 and "Admin" not in str(e.value.detail)
    with pytest.raises(survey.SurveyError) as e:                # 不是 xlsx：422（ClientExcelError 也是 SurveyError）
        ce.read_back(b"not a zip", items)
    assert e.value.status == 422


def test_materials_same_layout_code_from_product_config():
    code = _project("数据安全管理体系建设")
    c = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    r = c.get(f"/api/projects/{code}/survey/materials/client.xlsx")
    assert r.status_code == 200, r.text
    sheets = dict(read_sheets(r.content))
    rows = sheets["资料"]
    assert rows[2] == ce.HEAD and rows[3][0] == "M-01"
    assert re.search(r"已提供.*后补", _xml(r.content))
    assert ce.COVER in sheets and ce.PROGRESS in sheets
    # 非成员 404
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{code}/survey/materials/client.xlsx").status_code == 404
    assert c.get(f"/api/projects/{code}/survey/packs/P-99/client.xlsx").status_code == 404
