"""六期 A233（#1533）：模板库其余三类——离线记录表、PPT 母版、Word 样式纳入版本与锁定区。

三类各有版本、状态、变量表、锁定区（密级、资质边界页脚、修订说明位）与“哪些项目在用”；缺锁定区或锁定区被改拒收；
版式变更须知识专家认可后才能批；离线记录表与幻灯导出取生效模板并在审计记版本号，没有生效模板回退内置版不断档。"""
import io
import json

import pytest
from pptx import Presentation
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog
from app.project import template_kinds as tk
from app.project.selfeval import read_sheets

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project
from .test_doc_templates import mem  # noqa: F401  公司模板索引放内存
from .test_onsite_daily_a130 import _meeting, _project

REST = ("offline_form", "ppt_master", "word_style")
LOCKED = ("level", "footer", "revision")


def _c(roles, projects=None):
    return logged_in_client(app, create_user(roles, projects))


def _sections(kind: str, **change) -> dict[str, str]:
    return {**tk.KINDS[kind].builtin(), **change}


CHANGE = {"offline_form": {"title": "【公司版】{{客户名}} 离线确认表"}, "ppt_master": {"font": "黑体"},
          "word_style": {"body_font": "仿宋"}}


def _audit(action: str, code: str) -> dict:
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == action, AuditLog.project_code == code)
                       .order_by(AuditLog.id.desc())).first()
        return json.loads(a.detail)


def test_three_kinds_listed_with_locked_regions(mem):  # noqa: F811
    names = {tk.KINDS[k].name for k in REST}
    assert names == {"离线记录表", "PPT 母版", "Word 样式"}
    for k in REST:
        assert tk.KINDS[k].layout and set(LOCKED) <= set(tk.KINDS[k].locked_keys())
        assert "不构成任何测评或认证意见" in tk.KINDS[k].builtin()["footer"]
    body = _c(("knowledge_admin",)).get("/api/settings/templates/kinds").json()
    assert {k["kind"] for k in body["kinds"]} >= set(REST)
    assert next(k for k in body["kinds"] if k["kind"] == "ppt_master")["layout"] is True


@pytest.mark.parametrize("kind", REST)
def test_upload_needs_expert_then_approve_takes_effect(mem, kind):  # noqa: F811
    km, lead, ex = _c(("knowledge_admin",)), _c(("project_lead",)), _c(("knowledge_expert",))
    assert tk.render(None, kind, {"客户名": "BANK-A"} if kind == "offline_form" else {}).version is None
    r = km.post(f"/api/settings/templates/kinds/{kind}", json={"sections": _sections(kind, **CHANGE[kind]),
                                                                "note": "公司版式"})
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["status"] == "pending" and v["layout_change"] is True and v["needs_expert"] is True
    assert lead.post(f"/api/settings/templates/{v['id']}/approve").status_code == 409      # 未经专家认可
    assert ex.post(f"/api/settings/templates/{v['id']}/expert-ack").status_code == 200
    assert lead.post(f"/api/settings/templates/{v['id']}/approve").status_code == 200
    got = tk.render(None, kind, {"客户名": "BANK-A"} if kind == "offline_form" else {})
    assert got.version == v["id"] and got["revision"] == f"模板版本：{v['label']}"
    for key, val in CHANGE[kind].items():
        assert got[key] == val.replace("{{客户名}}", "BANK-A")


def test_same_text_first_version_needs_no_expert(mem):  # noqa: F811
    km = _c(("knowledge_admin",))
    v = km.post("/api/settings/templates/kinds/word_style", json={"sections": _sections("word_style"),
                                                                  "note": "首版"}).json()
    assert v["layout_change"] is False
    assert _c(("project_lead",)).post(f"/api/settings/templates/{v['id']}/approve").status_code == 200


@pytest.mark.parametrize("kind", REST)
def test_missing_or_changed_locked_region_rejected(mem, kind):  # noqa: F811
    km = _c(("knowledge_admin",))
    for key in LOCKED:
        sec = _sections(kind)
        sec.pop(key)
        r = km.post(f"/api/settings/templates/kinds/{kind}", json={"sections": sec, "note": "缺锁定区"})
        assert r.status_code == 422 and r.json()["detail"]["missing_locked"] == [key], r.text
        r = km.post(f"/api/settings/templates/kinds/{kind}",
                    json={"sections": _sections(kind, **{key: "改了"}), "note": "改锁定区", "clause_change": True})
        assert r.status_code == 422 and r.json()["detail"]["locked"] == [key]


def test_font_slot_validated(mem):  # noqa: F811
    km = _c(("knowledge_admin",))
    for bad in ("", "x" * 40, "宋体\n黑体", "{{客户名}}"):
        r = km.post("/api/settings/templates/kinds/ppt_master",
                    json={"sections": _sections("ppt_master", font=bad), "note": "字体"})
        assert r.status_code == 422, bad


def test_offline_form_export_uses_active_template_and_falls_back(mem):  # noqa: F811
    code = _project()
    mid, _ = _meeting(code)
    c = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    url = f"/api/projects/{code}/meetings/{mid}/offline.xlsx"
    r = c.get(url)                                                    # 无生效模板：内置版
    assert r.status_code == 200, r.text
    cover = [row[0] for row in dict(read_sheets(r.content))["封面与填写说明"] if row]
    assert cover[0] == f"{code} 离线确认表"
    assert tk.KINDS["offline_form"].builtin()["footer"] in cover and "模板版本：内置版" in cover
    assert _audit("meeting.offline_export", code)["template"] == 0
    km, lead, ex = _c(("knowledge_admin",)), _c(("project_lead",)), _c(("knowledge_expert",))
    v = km.post("/api/settings/templates/kinds/offline_form",
                json={"sections": _sections("offline_form", **CHANGE["offline_form"]), "note": "公司版"}).json()
    ex.post(f"/api/settings/templates/{v['id']}/expert-ack")
    lead.post(f"/api/settings/templates/{v['id']}/approve")
    cover = [row[0] for row in dict(read_sheets(c.get(url).content))["封面与填写说明"] if row]
    assert cover[0] == f"【公司版】{code} 离线确认表" and f"模板版本：{v['label']}" in cover
    assert _audit("meeting.offline_export", code)["template"] == v["id"]
    assert _audit("template.kind.use", code) == {"kind": "offline_form", "version": v["id"]}
    assert km.get("/api/settings/templates/kinds").json()["usage"][str(v["id"])] >= 1


def _deck_text(data: bytes) -> str:
    prs = Presentation(io.BytesIO(data))
    return "\n".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)


def test_pptx_export_uses_active_master_and_falls_back(mem):  # noqa: F811
    code = _new_project()
    c = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    c.put(f"{_base(code, 'D4')}/outline", json={"titles": ["一句话结论"]})
    c.put(f"{_base(code, 'D4')}/sections/1", json={"body": "- 值班覆盖不足"})
    url = f"{_base(code, 'D4')}/export?format=pptx"
    r = c.get(url)
    assert r.status_code == 200, r.text
    text = _deck_text(r.content)
    assert tk.KINDS["ppt_master"].builtin()["footer"] in text and "模板版本：内置版" in text
    assert _audit("deliverable.export", code)["ppt_master"] == 0
    km, lead, ex = _c(("knowledge_admin",)), _c(("project_lead",)), _c(("knowledge_expert",))
    v = km.post("/api/settings/templates/kinds/ppt_master",
                json={"sections": _sections("ppt_master", font="黑体"), "note": "公司字体"}).json()
    ex.post(f"/api/settings/templates/{v['id']}/expert-ack")
    lead.post(f"/api/settings/templates/{v['id']}/approve")
    r = c.get(url)
    assert f"模板版本：{v['label']}" in _deck_text(r.content)
    prs = Presentation(io.BytesIO(r.content))
    fonts = {run.font.name for s in prs.slides for sh in s.shapes if sh.has_text_frame
             for p in sh.text_frame.paragraphs for run in p.runs}
    assert "黑体" in fonts and "微软雅黑" not in fonts
    assert _audit("deliverable.export", code)["ppt_master"] == v["id"]
