"""六期 A168（#985）：公司模板审批、程序锁定区拒收、试导出与对比、客户模板随项目、导出链用生效模板。"""
import io

import pytest
from docx import Document
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog
from app.services import storage

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project

LOCKED = ("{{资质边界}}", "{{密级}}", "{{修订说明}}")


@pytest.fixture()
def mem(monkeypatch):
    objs: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, *a, **k: objs.__setitem__(key, data))
    monkeypatch.setattr(storage, "get", lambda area, key: objs[key])
    monkeypatch.setattr(storage, "stat", lambda area, key: object() if key in objs else None)
    monkeypatch.setattr(storage, "delete", lambda area, key: objs.pop(key, None))
    # 公司模板清单是全局的：每个用例从空开始
    return objs


def _tpl(*, skip: str = "", cover: str = "公司报告母版", footer_extra: str = "") -> bytes:
    doc = Document()
    doc.add_paragraph(cover)
    if skip != "{{密级}}":
        doc.add_paragraph("{{密级}}")
    if skip != "{{修订说明}}":
        doc.add_paragraph("修订：{{修订说明}}")
    doc.add_paragraph("{{正文}}")
    doc.add_paragraph("附：公司联系方式")
    footer = doc.sections[0].footer.paragraphs[0]
    footer.text = ("" if skip == "{{资质边界}}" else "{{资质边界}}") + footer_extra
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _c(roles, projects=None):
    return logged_in_client(app, create_user(roles, projects))


def _upload(c, data: bytes, note: str = "版本页加密级栏"):
    return c.post("/api/settings/templates", data={"note": note},
                  files={"file": ("母版.docx", data, "application/octet-stream")})


def _all_text(doc) -> str:
    parts = [p.text for p in doc.paragraphs]
    for s in doc.sections:
        parts += [p.text for p in s.footer.paragraphs] + [p.text for p in s.header.paragraphs]
    return "\n".join(parts)


@pytest.mark.parametrize("skip", LOCKED)
def test_missing_lock_region_rejected(mem, skip):
    km = _c(("knowledge_admin",))
    r = _upload(km, _tpl(skip=skip))
    assert r.status_code == 422, r.text
    assert "拒收" in r.json()["detail"]["summary"] and len(r.json()["detail"]["missing"]) == 1
    assert km.get("/api/settings/templates").json()["versions"] == []
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "template.company.upload")
                       .order_by(AuditLog.id.desc())).first()
        assert a.result == "blocked" and "母版" not in a.detail


def test_qual_footer_must_be_in_footer(mem):
    doc = Document(io.BytesIO(_tpl(skip="{{资质边界}}")))
    doc.add_paragraph("{{资质边界}}")                  # 写在正文里不算页脚
    buf = io.BytesIO()
    doc.save(buf)
    r = _upload(_c(("knowledge_admin",)), buf.getvalue())
    assert r.status_code == 422 and r.json()["detail"]["missing"] == ["资质边界页脚"]


def test_not_docx_and_secret_rejected(mem):
    km = _c(("knowledge_admin",))
    assert _upload(km, b"not a docx").status_code == 422
    assert _upload(km, _tpl(footer_extra=" 口令 password=Zx9!kQ2#vB7$")).status_code == 422
    assert _upload(km, _tpl(), note="").status_code == 422


def test_approval_flow_and_export_uses_only_approved(mem):
    km, lead, lead2 = _c(("knowledge_admin",)), _c(("project_lead",)), _c(("project_lead",))
    assert lead.post("/api/settings/templates", data={"note": "x"},
                     files={"file": ("a.docx", _tpl(), "application/octet-stream")}).status_code == 403
    r = _upload(km, _tpl(cover="母版甲"))
    assert r.status_code == 201, r.text
    v1 = r.json()
    assert v1["status"] == "pending" and v1["label"].startswith("v") and v1["status_name"] == "待业务负责人审批"
    assert km.post(f"/api/settings/templates/{v1['id']}/approve").status_code == 403      # 知识管理员不能批

    # 未审批模板不生效：导出仍用内置模板
    code = _new_project()
    cons = _c(("consultant",), {code: "manager"})
    cons.put(f"{_base(code)}/outline", json={"titles": ["现状"]})
    doc = Document(io.BytesIO(cons.get(f"{_base(code)}/export").content))
    assert "母版甲" not in _all_text(doc)

    assert lead.post(f"/api/settings/templates/{v1['id']}/reject", json={"reason": ""}).status_code == 422
    assert lead.post(f"/api/settings/templates/{v1['id']}/approve").json()["status"] == "active"
    assert lead2.post(f"/api/settings/templates/{v1['id']}/approve").status_code == 409

    r = cons.get(f"{_base(code)}/export")
    text = _all_text(Document(io.BytesIO(r.content)))
    assert "母版甲" in text and "不构成等级保护测评" in text and f"仅限 {code} 项目使用" in text
    assert "{{" not in text and "1　现状" in text
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "deliverable.export",
                                              AuditLog.project_code == code).order_by(AuditLog.id.desc())).first()
        assert f'"company-v{v1["id"]}"' in a.detail

    # 第二版：批准前旧版继续用；批准后旧版被替代
    v2 = _upload(km, _tpl(cover="母版乙")).json()
    assert "母版甲" in _all_text(Document(io.BytesIO(cons.get(f"{_base(code)}/export").content)))
    cmp = km.get(f"/api/settings/templates/{v2['id']}/compare").json()
    assert cmp["base"] == v1["label"]
    rows = {x["part"]: x for x in cmp["rows"]}
    assert rows["封面与正文"]["changed"] and not rows["页脚"]["changed"] and any(x.get("locked") for x in cmp["rows"])
    lead2.post(f"/api/settings/templates/{v2['id']}/approve")
    vs = {v["id"]: v["status"] for v in km.get("/api/settings/templates").json()["versions"]}
    assert vs == {v1["id"]: "superseded", v2["id"]: "active"}
    assert "母版乙" in _all_text(Document(io.BytesIO(cons.get(f"{_base(code)}/export").content)))


def test_uploader_cannot_approve_own(mem):
    both = _c(("knowledge_admin", "project_lead"))
    v = _upload(both, _tpl()).json()
    assert both.post(f"/api/settings/templates/{v['id']}/approve").status_code == 403
    r = _c(("project_lead",)).post(f"/api/settings/templates/{v['id']}/reject", json={"reason": "页眉错位，重做"})
    assert r.json()["status"] == "rejected" and r.json()["reject_reason"] == "页眉错位，重做"


def test_trial_export_and_modes(mem):
    km = _c(("knowledge_admin",))
    v = _upload(km, _tpl(cover="试导出母版")).json()
    r = km.get(f"/api/settings/templates/{v['id']}/trial")
    assert r.status_code == 200
    text = _all_text(Document(io.BytesIO(r.content)))
    assert "试导出母版" in text and "BANK-A" in text and "试导出样张" in text and "不构成" in text and "{{" not in text
    assert km.get("/api/settings/templates").json()["mode"] == "maintain"
    assert _c(("project_lead",)).get("/api/settings/templates").json()["mode"] == "approve"
    code = _new_project()
    pm = _c(("consultant",), {code: "manager"})
    assert pm.get("/api/settings/templates").json()["mode"] == "readonly"
    assert pm.get(f"/api/settings/templates/{v['id']}/trial").status_code == 403
    assert _c(("sys_admin",)).get("/api/settings/templates").status_code == 403         # 系统管理员只管存储备份


def test_storage_disabled(monkeypatch):
    monkeypatch.setattr(storage, "enabled", lambda: False)   # 别的测试或环境可能已开对象存储
    km = _c(("knowledge_admin",))
    assert km.get("/api/settings/templates").json()["storage"] is False
    assert _upload(km, _tpl()).status_code == 503


def test_client_template_manager_only_and_used_in_export(mem):
    code = _new_project()
    pm = _c(("consultant",), {code: "manager"})
    member = _c(("consultant",), {code: "member"})
    url = f"/api/projects/{code}/client-template"
    f = {"file": ("客户模板.docx", _tpl(cover="客户指定母版"), "application/octet-stream")}
    assert member.post(url, files=f).status_code == 403
    bad = {"file": ("x.docx", _tpl(skip="{{资质边界}}"), "application/octet-stream")}
    assert pm.post(url, files=bad).status_code == 422
    r = pm.post(url, files=f)
    assert r.status_code == 201 and r.json()["template"]["sha"]
    assert member.get(url).json()["template"] is not None
    assert all(k.startswith(f"{code}/templates/") for k in mem)          # 存项目前缀：项目资料删除时一并删除
    pm.put(f"{_base(code)}/outline", json={"titles": ["现状"]})
    text = _all_text(Document(io.BytesIO(pm.get(f"{_base(code)}/export").content)))
    assert "客户指定母版" in text and "不构成" in text
    assert member.delete(url).status_code == 403
    assert pm.delete(url).status_code == 204 and mem == {}
    assert pm.get(url).json()["template"] is None


def test_client_template_refused_for_strict(mem):
    code = _new_project("strict")
    pm = _c(("consultant",), {code: "manager"})
    r = pm.post(f"/api/projects/{code}/client-template",
                files={"file": ("x.docx", _tpl(), "application/octet-stream")})
    assert r.status_code == 409 and mem == {}


def _tpl_cards(c) -> list[dict]:
    return [t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "template_approval"]


def test_pending_template_makes_lead_approval_card(mem):
    """#1150 D20：待审批的公司模板给咨询业务负责人出审批卡，链到规则与阈值 › 公司模板；上传人自己不出；批完收卡。"""
    km, lead = _c(("knowledge_admin",)), _c(("project_lead",))
    both = _c(("knowledge_admin", "project_lead"))
    assert _tpl_cards(lead) == []
    v = _upload(km, _tpl()).json()
    cards = _tpl_cards(lead)
    assert len(cards) == 1, cards
    card = cards[0]
    assert card["ref_id"] == v["id"] and card["link"] == "/settings/rules?tab=tpl"
    assert card["action"] == "去审批" and v["label"] in card["title"]
    assert "版本页加密级栏" not in str(card)                     # 卡片不带修订说明原文
    assert _tpl_cards(km) == []                                 # 知识管理员不审批
    mine = _upload(both, _tpl(cover="自己传的")).json()
    assert mine["id"] not in [t["ref_id"] for t in _tpl_cards(both)]   # 上传人不能自批，不出卡
    lead.post(f"/api/settings/templates/{v['id']}/approve")
    assert v["id"] not in [t["ref_id"] for t in _tpl_cards(lead)]


def test_client_template_shows_level_and_terms_1149(mem):
    """六期 #1149 D17：对外格式并入密级标注与术语口径（只读，随档位与 D1/D3 自动建的术语表）。"""
    from app.models import Project, ProjectTerm
    code, strict = _new_project(), _new_project("strict")
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        db.add_all([ProjectTerm(project_id=pid, kind="term", category="部门", name="SOC 值班组", source="D1"),
                    ProjectTerm(project_id=pid, kind="term", category="系统", name="告警平台", source="D3"),
                    ProjectTerm(project_id=pid, kind="number", category="人数", name="值班人员", value="6人",
                                source="D3")])
        db.commit()
    pm = _c(("consultant",), {code: "manager", strict: "manager"})
    r = pm.get(f"/api/projects/{code}/client-template").json()
    assert r["level"] == f"密级：敏感 · 仅限 {code} 项目使用"
    assert r["terms"] == {"term": 2, "number": 1, "sample": ["SOC 值班组", "告警平台"]}
    s = pm.get(f"/api/projects/{strict}/client-template").json()
    assert "严格保护" in s["level"] and s["terms"] == {"term": 0, "number": 0, "sample": []}


def test_compare_without_storage_is_503_not_500(monkeypatch):
    """#1124 白盒渗透 W-08：对象存储未启用时对比接口曾抛 StorageDisabled 变成 500（同组试导出、审批都是 503）。"""
    from fastapi.testclient import TestClient

    from app.services import storage

    monkeypatch.setattr(storage, "enabled", lambda: False)   # CI 的 PostgreSQL 任务配了对象存储，这里强制关掉

    from .conftest import login

    with TestClient(app, raise_server_exceptions=False) as c:
        c.headers["X-CSRF-Token"] = login(c, *create_user(("knowledge_admin",))).json()["csrf_token"]
        assert c.get("/api/settings/templates/1/compare").status_code == 503
