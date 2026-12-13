"""四期 A49：知识库补文档类型——仅所有者口令 PDF、Excel（.xlsx）、PowerPoint（.pptx）、OSCAL JSON。样例全部测试内生成。"""
import io
import json
import zipfile

import pytest

from app.kb import parse

from .kb_samples import text_pdf_bytes

PAGES = ["Shift handover must review open incidents and escalations",
         "Night shift handled by the managed provider first"]


def _encrypted_pdf(user_password: str) -> bytes:
    import pypdf

    w = pypdf.PdfWriter(clone_from=io.BytesIO(text_pdf_bytes(PAGES)))
    w.encrypt(user_password=user_password, owner_password="owner-secret", algorithm="RC4-128")
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def test_owner_password_only_pdf_parsed():
    doc = parse.parse("angola.pdf", _encrypted_pdf(""))
    assert doc.kind == "pdf" and doc.pages == 2
    assert "Shift handover" in doc.sections[0].text


def test_open_password_pdf_still_rejected():
    with pytest.raises(parse.ParseError, match="已加密"):
        parse.parse("locked.pdf", _encrypted_pdf("open-me"))


def _xlsx(sheets: dict[str, list[list[str]]], *, formula: bool = False, macro: bool = False) -> bytes:
    shared: list[str] = []
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        names = "".join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(sheets, 1))
        z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                   f"<sheets>{names}</sheets></workbook>")
        rels = "".join(f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml" '
                       'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
                       for i in range(1, len(sheets) + 1))
        z.writestr("xl/_rels/workbook.xml.rels",
                   f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>')
        for i, rows in enumerate(sheets.values(), 1):
            xml_rows = []
            for r, row in enumerate(rows, 1):
                cells = []
                for c, v in enumerate(row):
                    shared.append(v)
                    cells.append(f'<c r="{chr(65 + c)}{r}" t="s"><v>{len(shared) - 1}</v></c>')
                if formula and r == len(rows):
                    cells.append(f'<c r="{chr(65 + len(row))}{r}"><f>SUM(A1:A2)</f><v>42</v></c>')
                xml_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
            z.writestr(f"xl/worksheets/sheet{i}.xml",
                       '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                       f'<sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
        sst = "".join(f"<si><t>{v}</t></si>" for v in shared)
        z.writestr("xl/sharedStrings.xml",
                   f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{sst}</sst>')
        if macro:
            z.writestr("xl/vbaProject.bin", b"\x00")
    return buf.getvalue()


def test_xlsx_sheet_per_section_rows_joined():
    data = _xlsx({"告警分级": [["级别", "响应时限"], ["一级", "15 分钟"]], "值班": [["班次", "人数"], ["夜班", "2"]]},
                 formula=True)
    doc = parse.parse("分级.xlsx", data)
    assert doc.kind == "xlsx"
    assert [s.heading for s in doc.sections] == ["告警分级", "值班"]
    assert doc.sections[0].text.splitlines()[0] == "级别 | 响应时限"
    assert "一级 | 15 分钟 | 42" in doc.sections[0].text      # 公式只取缓存值
    assert "SUM(" not in doc.full_text()


def test_xlsx_with_macro_rejected():
    with pytest.raises(parse.ParseError, match="宏"):
        parse.parse("a.xlsx", _xlsx({"S": [["a"]]}, macro=True))
    with pytest.raises(parse.ParseError, match="宏"):
        parse.parse("a.xlsm", _xlsx({"S": [["a"]]}))


def _pptx() -> bytes:
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "监控体系"
    s1.placeholders[1].text = "七乘二十四小时值守"
    s1.notes_slide.notes_text_frame.text = "讲解时强调交接班"
    s2 = prs.slides.add_slide(prs.slide_layouts[6])            # 空白版式，无标题
    tbl = s2.shapes.add_table(2, 2, Inches(1), Inches(1), Inches(4), Inches(1)).table
    for r, row in enumerate([["级别", "时限"], ["一级", "15 分钟"]]):
        for c, v in enumerate(row):
            tbl.cell(r, c).text = v
    s3 = prs.slides.add_slide(prs.slide_layouts[5])
    s3.shapes.title.text = "隐藏页"
    s3._element.set("show", "0")
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def test_pptx_slide_per_section_with_table_notes_and_hidden_skipped():
    doc = parse.parse("汇报.pptx", _pptx())
    assert doc.kind == "pptx"
    assert [s.heading for s in doc.sections] == ["监控体系", "第 2 页"]
    assert "七乘二十四小时值守" in doc.sections[0].text and "交接班" in doc.sections[0].text
    assert "一级 | 15 分钟" in doc.sections[1].text
    assert "隐藏页" not in doc.full_text() and doc.hidden >= 1


OSCAL = {"catalog": {"uuid": "x", "metadata": {"title": "示例控制框架"}, "groups": [{"id": "ac", "title": "访问控制",
         "controls": [{"id": "ac-1", "title": "策略与规程", "parts": [{"name": "statement", "prose": "制定访问控制策略。",
                       "parts": [{"name": "item", "prose": "每年复核。"}]}],
                       "controls": [{"id": "ac-1.1", "title": "增强项", "parts": [{"name": "statement", "prose": "自动化复核。"}]}]}]}]}}


def test_oscal_catalog_control_per_section():
    doc = parse.parse("catalog.json", json.dumps(OSCAL, ensure_ascii=False).encode())
    assert doc.kind == "oscal"
    assert [s.heading for s in doc.sections] == ["ac-1 策略与规程", "ac-1.1 增强项"]
    assert "制定访问控制策略。" in doc.sections[0].text and "每年复核。" in doc.sections[0].text


@pytest.mark.parametrize(("name", "data", "msg"), [
    ("a.json", b'{"profile": {}}', "OSCAL"),
    ("a.json", b"not json", "OSCAL"),
    ("a.xlsx", b"not a zip", "不是 .xlsx"),
    ("a.pptx", b"not a zip", "不是 .pptx"),
])
def test_new_kinds_bad_files_rejected(name, data, msg):
    with pytest.raises(parse.ParseError, match=msg):
        parse.parse(name, data)


def test_zip_without_matching_part_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<w/>")
    with pytest.raises(parse.ParseError, match="不是 .xlsx"):
        parse.parse("a.xlsx", buf.getvalue())
    with pytest.raises(parse.ParseError, match="不是 .pptx"):
        parse.parse("a.pptx", buf.getvalue())


def test_xlsx_with_doctype_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", '<!DOCTYPE x [<!ENTITY a "aaaa">]><workbook/>')
    with pytest.raises(parse.ParseError, match="不安全"):
        parse.parse("a.xlsx", buf.getvalue())


def test_xlsx_with_utf16_doctype_rejected():
    """#1388：UTF-16 编码的 DOCTYPE 按字节查不到，须按文件自身编码拒收（expat 的 DTD 类拒绝服务漏洞走不到）。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        xml = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "aaaa">]><workbook>&a;</workbook>'
        z.writestr("xl/workbook.xml", xml.encode("utf-16"))
    with pytest.raises(parse.ParseError, match="不安全"):
        parse.parse("a.xlsx", buf.getvalue())
