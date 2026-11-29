"""四期 A43：下载改完传回（docs/交付链输入输出方案.md 第七节 10）。
PPT 导出时每页每个元素带隐藏编号（形状名 cp:p页号:元素，页号与 A35③ 按组件改稿一致）；顾问在本地改完传回，
平台逐页比对，改动分为措辞 / 版式 / 口径 / 事实 / 结构：措辞直接生效；口径、事实要人选怎么处理；
结构（删页、并页）须项目经理确认；编号丢失的内容按新增处理并提示。文件不保存，审计不记正文。"""
import io
import json

import pytest
from pptx import Presentation
from pptx.util import Emu
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project

BODY1 = ("开篇说明 [推断]。\n\n## 人员与排班\n\n- SOC 现有 6 人，全部白班 [推断]\n- 交接班记录为纸质\n\n"
         "## 升级流程\n\n- 无升级流程\n- 告警靠人工盯屏\n\n| 项目 | 现状 |\n|---|---|\n| 值班 | 白班 |")
BODY2 = "夜间无人值守 [推断]。\n\n建议设立夜班。"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "manager"})
    c = logged_in_client(app, user)
    assert c.put(f"{_base(code)}/outline", json={"titles": ["现状梳理", "差距分析"]}).status_code == 200
    assert c.put(f"{_base(code)}/sections/1", json={"body": BODY1}).status_code == 201
    assert c.put(f"{_base(code)}/sections/2", json={"body": BODY2}).status_code == 201
    yield code, c
    c.__exit__(None, None, None)


def _export(c, code: str):
    r = c.get(f"{_base(code)}/export", params={"format": "pptx"})
    assert r.status_code == 200, r.text
    return Presentation(io.BytesIO(r.content))


def _bytes(prs) -> bytes:
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _upload(c, code: str, data: bytes, decisions: dict | None = None):
    return c.post(f"{_base(code)}/component-return", files={"file": ("回传.pptx", data, PPTX)},
                  data={"decisions": json.dumps(decisions or {})})


def _shape(prs, name: str):
    return next(sh for s in prs.slides for sh in s.shapes if sh.name == name)


def _set(shape, idx: int, text: str) -> None:
    p = shape.text_frame.paragraphs[idx]
    for r in p.runs[1:]:
        r._r.getparent().remove(r._r)
    p.runs[0].text = text


def _body(c, code: str, seq: int = 1) -> str:
    return c.get(f"{_base(code)}/sections/{seq}").json()["body"]


def test_export_tags_match_component_pages(proj):
    code, c = proj
    prs = _export(c, code)
    names = {sh.name for s in prs.slides for sh in s.shapes}
    pages = c.get(f"{_base(code)}/pages").json()["pages"]
    for p in pages:
        assert f"cp:p{p['no']}:title" in names
    assert "cp:p2:points" in names and "cp:p4:chart" in names
    assert all(n.startswith("cp:") for n in names)              # 封面、页脚、草稿标记都带 cp:x
    assert prs.core_properties.identifier.startswith("CP-EXPORT-")


def test_wording_applies_directly_and_audit_has_no_text(proj):
    code, c = proj
    prs = _export(c, code)
    _set(_shape(prs, "cp:p2:points"), 1, "• 交接班记录仍为纸质登记")
    r = _upload(c, code, _bytes(prs))
    assert r.status_code == 200, r.text
    out = r.json()
    assert not out["needs_decision"]
    assert [i["category"] for i in out["items"]] == ["措辞"]
    assert out["changed"][0]["seq"] == 1
    body = _body(c, code)
    assert "- 交接班记录仍为纸质登记" in body and "- SOC 现有 6 人" in body
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "deliverable.component_return")).all()[-1]
        assert "纸质" not in a.detail and '"措辞": 1' in a.detail


def test_fact_needs_decision_then_written(proj):
    code, c = proj
    prs = _export(c, code)
    _set(_shape(prs, "cp:p2:points"), 0, "• SOC 现有 8 人，全部白班 [推断]")
    data = _bytes(prs)
    r = _upload(c, code, data)
    assert r.status_code == 200 and r.json()["needs_decision"]
    item = r.json()["items"][0]
    assert item["category"] == "事实" and set(item["options"]) >= {"sync", "here", "skip"}
    assert "8 人" not in _body(c, code)                          # 未决定前不写
    r = _upload(c, code, data, {item["id"]: "here"})
    assert r.status_code == 200 and not r.json()["needs_decision"], r.text
    assert "SOC 现有 8 人" in _body(c, code)


def test_skip_decision_keeps_original(proj):
    code, c = proj
    prs = _export(c, code)
    _set(_shape(prs, "cp:p2:points"), 0, "• SOC 现有 9 人，全部白班 [推断]")
    data = _bytes(prs)
    item = _upload(c, code, data).json()["items"][0]
    r = _upload(c, code, data, {item["id"]: "skip"})
    assert r.status_code == 200 and r.json()["changed"] == []
    assert "6 人" in _body(c, code)


def test_deleted_page_is_structure_needs_manager(proj):
    code, c = proj
    prs = _export(c, code)
    sld = next(s for s in prs.slides if any(sh.name == "cp:p3:title" for sh in s.shapes))
    sid = prs.slides._sldIdLst
    sid.remove(next(x for x in sid if x.rId == next(r for r, p in prs.part.rels.items() if p.target_part is sld.part)))
    data = _bytes(prs)
    r = _upload(c, code, data)
    item = r.json()["items"][0]
    assert item["category"] == "结构" and item["kind"] == "删页" and r.json()["needs_decision"]

    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    try:
        r = _upload(member, code, data, {item["id"]: "apply"})
        assert r.status_code == 403 and "项目经理" in r.json()["detail"]
    finally:
        member.__exit__(None, None, None)
    r = _upload(c, code, data, {item["id"]: "apply"})
    assert r.status_code == 200, r.text
    body = _body(c, code)
    assert "升级流程" not in body and "告警靠人工盯屏" not in body and "| 值班 | 白班 |" in body


def test_untagged_text_added_as_new_with_hint(proj):
    code, c = proj
    prs = _export(c, code)
    sld = next(s for s in prs.slides if any(sh.name == "cp:p2:title" for sh in s.shapes))
    tb = sld.shapes.add_textbox(Emu(0), Emu(0), Emu(100000), Emu(100000))
    tb.text_frame.text = "新增一条：值班表未公示"
    r = _upload(c, code, _bytes(prs))
    assert r.status_code == 200, r.text
    item = r.json()["items"][0]
    assert item["category"] == "新增" and "编号" in item["hint"]
    body = _body(c, code)
    assert body.index("新增一条：值班表未公示") > body.index("交接班记录为纸质")
    assert body.index("新增一条：值班表未公示") < body.index("## 升级流程")


def test_table_cell_change_and_layout_move(proj):
    code, c = proj
    prs = _export(c, code)
    t = _shape(prs, "cp:p4:chart")
    t.table.cell(1, 1).text_frame.paragraphs[0].runs[0].text = "白班加夜班"
    box = _shape(prs, "cp:p3:points")
    box.left = box.left + 500000
    r = _upload(c, code, _bytes(prs))
    cats = {i["category"] for i in r.json()["items"]}
    assert "版式" in cats
    assert r.status_code == 200 and not r.json()["needs_decision"], r.text
    assert "| 值班 | 白班加夜班 |" in _body(c, code)


def test_conflict_guard_and_refusals(proj):
    code, c = proj
    prs = _export(c, code)
    _set(_shape(prs, "cp:p2:points"), 1, "• 交接班记录仍为纸质")
    data = _bytes(prs)
    assert c.put(f"{_base(code)}/sections/1", json={"body": BODY1 + "\n\n补一句。"}).status_code == 201
    assert _upload(c, code, data).status_code == 409

    prs = _export(c, code)
    _set(_shape(prs, "cp:p2:points"), 1, "• 核心交换机管理口令 Abc@12345")
    assert _upload(c, code, _bytes(prs)).status_code == 422

    assert _upload(c, code, b"not a pptx").status_code == 422
    blank = Presentation()
    blank.slides.add_slide(blank.slide_layouts[5])
    assert _upload(c, code, _bytes(blank)).status_code == 422          # 不是本平台导出

    outsider = logged_in_client(app, create_user(("consultant",)))
    try:
        assert _upload(outsider, code, data).status_code == 404
    finally:
        outsider.__exit__(None, None, None)
