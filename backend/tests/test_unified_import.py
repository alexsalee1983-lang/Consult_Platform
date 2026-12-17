"""六期 A210（#1497）：统一导入——一个入口、隐藏编号自动对位、逐处接受。
机密级命中整份拦截并审计（无原文）；Word / PPT 材料编辑稿与客户 Excel 三类编号文件各自对位；Excel 条目版本不同照样按编号对上；
无编号进未对位清单；别的项目导出的文件拒收并说明；非项目成员 404；apply 时平台里已改同一章 409；逐处接受只写接受的章。"""
import json

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog
from app.project import client_excel as ce

from . import test_component_return as tc
from . import test_word_return as tw
from .conftest import create_user, logged_in_client
from .test_deliverables import _base



def _imp(c, code: str, data: bytes, name: str = "回传.docx"):
    return c.post(f"/api/projects/{code}/import", files={"file": (name, data, "application/octet-stream")})


def _apply(c, code: str, batch: str, data: bytes, accept: list[str], reject: list[str] | None = None,
           name: str = "回传.docx"):
    return c.post(f"/api/projects/{code}/import/{batch}/apply", files={"file": (name, data, "application/octet-stream")},
                  data={"accept": json.dumps(accept), "reject": json.dumps(reject or [])})


proj = tw.proj
pproj = tc.proj


def test_word_edit_matched_and_only_accepted_sections_written(proj):
    code, c, _ = proj
    doc = tw._export(c, code)
    tw._replace(doc, "建议设立夜班。", "建议设立夜班并配置 2 人。")
    tw._replace(doc, "（本章还没有正文）", "第三章离线补写。")
    data = tw._bytes(doc)
    r = _imp(c, code, data)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["type"] == "edit" and out["type_name"] == "材料编辑稿" and out["target"] == "D4"
    assert out["status"] == "matched" and out["export_id"]
    assert [i["id"] for i in out["items"]] == ["s2", "s3"]
    s2 = out["items"][0]
    assert "建议设立夜班。" in s2["old"] and "配置 2 人" in s2["new"] and s2["source"] == out["export_id"]
    assert c.get(f"{_base(code)}/sections/2").json()["current_version"] == 1          # 只比对不写
    r = _apply(c, code, out["batch"], data, ["s2"], ["s3"])
    assert r.status_code == 200, r.text
    assert [x["seq"] for x in r.json()["changed"]] == [2]
    assert "配置 2 人" in c.get(f"{_base(code)}/sections/2").json()["body"]
    assert c.get(f"{_base(code)}/sections/3").json()["current_version"] == 0


def test_apply_conflict_409_and_batch_mismatch(proj):
    code, c, _ = proj
    doc = tw._export(c, code)
    tw._replace(doc, "建议设立夜班。", "Word 里改过。")
    data = tw._bytes(doc)
    batch = _imp(c, code, data).json()["batch"]
    assert c.put(f"{_base(code)}/sections/2", json={"body": "平台里同时改过。"}).status_code == 201
    r = _apply(c, code, batch, data, ["s2"])
    assert r.status_code == 409 and "第 2 章" in r.json()["detail"]
    assert _apply(c, code, "0" * 16, data, ["s2"]).status_code == 409


def test_guard_blocks_whole_file_audit_without_text(proj):
    code, c, _ = proj
    doc = tw._export(c, code)
    tw._replace(doc, "建议设立夜班。", "核心交换机管理口令 Abc@12345")
    r = _imp(c, code, tw._bytes(doc))
    assert r.status_code == 422 and r.json()["detail"]["blocked"] is True
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "project.import",
                                              AuditLog.project_code == code)).all()[-1]
        assert a.result == "blocked" and "Abc@12345" not in a.detail and "guard" in a.detail


def test_unnumbered_file_goes_to_unmatched_list(proj):
    code, c, _ = proj
    from docx import Document
    doc = Document()
    doc.add_paragraph("2026-12-10 运维部访谈纪要：值班表按周排。")
    data = tw._bytes(doc)   # 只序列化一次：docx 打包带时间戳，两次生成可能跨秒不同，批次哈希对不上
    r = _imp(c, code, data, "访谈纪要.docx")
    assert r.status_code == 200
    out = r.json()
    assert out["status"] == "unmatched" and out["items"] == []
    assert {t["name"] for t in out["types"]} >= {"问卷回填", "访谈记录", "观察记录", "签回件", "资料", "材料编辑稿"}
    assert _apply(c, code, out["batch"], data, ["s1"], name="访谈纪要.docx").status_code == 422


def test_foreign_project_export_refused_with_reason(proj):
    code, c, _ = proj
    data = tw._bytes(tw._export(c, code))
    other = tw._new_project()
    oc = logged_in_client(app, create_user(("consultant",), {other: "member"}))
    try:
        r = _imp(oc, other, data)
        assert r.status_code == 422 and "本项目导出" in r.json()["detail"] and code not in r.json()["detail"]
    finally:
        oc.__exit__(None, None, None)


def test_non_member_404(proj):
    code, c, _ = proj
    data = tw._bytes(tw._export(c, code))
    outsider = logged_in_client(app, create_user(("consultant",)))
    try:
        assert _imp(outsider, code, data).status_code == 404
        assert _apply(outsider, code, "0" * 16, data, ["s2"]).status_code == 404
    finally:
        outsider.__exit__(None, None, None)


def test_ppt_edit_matched_items_and_reject_keeps_original(pproj):
    code, c = pproj
    prs = tc._export(c, code)
    tc._set(tc._shape(prs, "cp:p2:points"), 0, "• SOC 现有 8 人，全部白班 [推断]")
    data = tc._bytes(prs)
    r = _imp(c, code, data, "回传.pptx")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["type"] == "edit" and out["format"] == "pptx" and out["target"] == "D4"
    item = out["items"][0]
    assert item["category"] == "事实" and "8 人" in item["new"]
    assert "8 人" not in tc._body(c, code)
    r = _apply(c, code, out["batch"], data, [], [item["id"]], name="回传.pptx")
    assert r.status_code == 422                                     # 一处都没接受：不写
    r = _apply(c, code, out["batch"], data, [item["id"]], name="回传.pptx")
    assert r.status_code == 200, r.text
    assert "SOC 现有 8 人" in tc._body(c, code)


def test_client_excel_matched_by_hidden_ids_even_old_version(proj):
    code, c, _ = proj
    old = [ce.Item(code="SOC-ORG-001", text="是否有夜班", domain="组织", choices=["A", "B"])]
    data = ce.build("questionnaire", "P-01", code, old)
    r = _imp(c, code, data, "问卷.xlsx")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["type"] == "questionnaire" and out["type_name"] == "问卷回填" and out["target"] == "P-01"
    assert out["status"] == "matched" and out["template"] == ce.items_hash(old)
    assert "隐藏编号" in out["note"]


def test_foreign_project_client_excel_refused(proj):
    code, c, _ = proj
    items = [ce.Item(code="SOC-ORG-001", text="是否有夜班", domain="组织", choices=["A", "B"])]
    data = ce.build("questionnaire", "P-01", code, items)
    other = tw._new_project()
    oc = logged_in_client(app, create_user(("consultant",), {other: "member"}))
    try:
        r = _imp(oc, other, data, "问卷.xlsx")
        assert r.status_code == 422 and "本项目导出" in r.json()["detail"] and code not in r.json()["detail"]
    finally:
        oc.__exit__(None, None, None)
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "project.import", AuditLog.project_code == other)
                       .order_by(AuditLog.id.desc())).first()
        assert a is not None and a.result == "blocked" and json.loads(a.detail)["reason"] == "foreign"
