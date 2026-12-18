"""六期 A214（#1501）：模板库五类文本模板——取生效模板 + 变量填充，无模板回退内置版；锁定区被改拒收；变量越界 422；
授权与告知书条款改动无业务负责人批准不生效；“哪些项目在用”按审计里记下的版本号计数。"""
import io

import pytest
from docx import Document
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Project
from app.project import disposal, kickoff_pack, template_kinds as tk

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_doc_templates import mem  # noqa: F401  公司模板索引放内存

SAMPLES = {
    "notice": {"客户名": "BANK-A", "数据保护等级": "标准保护", "保存期限": 6, "处置方式": "删除", "资料范围": "制度文件"},
    "scope_confirm": {"客户名": "BANK-A"},
    "acceptance": {"客户名": "BANK-A"},
    "disposal": {"客户名": "BANK-A", "保存期限": 6, "验收日": "2027-03-12", "到期删除日": "2027-09-12"},
    "minutes_client": {"客户名": "BANK-A", "会议名": "启动会", "时间": "2026-11-26 14:00"},
    "minutes_internal": {"客户名": "BANK-A", "会议名": "启动会", "时间": "2026-11-26 14:00"},
}


def _c(roles, projects=None):
    return logged_in_client(app, create_user(roles, projects))


def _sections(kind: str, **change) -> dict[str, str]:
    return {**tk.KINDS[kind].builtin(), **change}


def _paras(data: bytes) -> list[str]:
    return [p.text for p in Document(io.BytesIO(data)).paragraphs]


def test_five_kinds_listed():
    assert set(SAMPLES) | {"offline_form", "ppt_master", "word_style"} == set(tk.KINDS)   # A233 另三类见 test_template_rest_a233
    names = [k.name for k in tk.KINDS.values()]
    for n in ("授权与告知书", "范围与计划确认单", "验收单", "数据处置确认书", "会议纪要（客户版）", "会议纪要（内部版）"):
        assert n in names
    assert [v.name for v in tk.KINDS["notice"].variables] == ["客户名", "数据保护等级", "保存期限", "处置方式", "资料范围"]


@pytest.mark.parametrize("kind", list(SAMPLES))
def test_template_and_builtin_agree_on_variables_and_locked(mem, kind):  # noqa: F811
    """无模板回退内置版；生效模板（改可写段）与内置版逐变量、锁定区一致。"""
    builtin = tk.render(None, kind, SAMPLES[kind])
    assert builtin.version is None
    assert "{{" not in "".join(builtin.sections.values())
    km, lead = _c(("knowledge_admin",)), _c(("project_lead",))
    r = km.post(f"/api/settings/templates/kinds/{kind}",
                json={"sections": _sections(kind, title="【公司版】" + tk.KINDS[kind].builtin()["title"]),
                      "note": "标题加公司版"})
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == kind and r.json()["status"] == "pending"
    assert tk.render(None, kind, SAMPLES[kind]).version is None          # 未批准不生效
    assert lead.post(f"/api/settings/templates/{r.json()['id']}/approve").status_code == 200
    got = tk.render(None, kind, SAMPLES[kind])
    assert got.version == r.json()["id"] and got["title"].startswith("【公司版】")
    assert got.variables == builtin.variables and got.locked == builtin.locked


def test_locked_region_change_rejected(mem):  # noqa: F811
    km = _c(("knowledge_admin",))
    r = km.post("/api/settings/templates/kinds/acceptance",
                json={"sections": _sections("acceptance", intro="本单即为验收结论。"), "note": "改声明"})
    assert r.status_code == 422 and r.json()["detail"]["locked"] == ["intro"]
    # 条款改动声明只对告知书、处置确认书有效，其他类锁定区一律不许改
    r = km.post("/api/settings/templates/kinds/acceptance", json={
        "sections": _sections("acceptance", intro="改了"), "note": "改声明", "clause_change": True})
    assert r.status_code == 422
    # 未声明条款改动，告知书条款被改也拒收
    r = km.post("/api/settings/templates/kinds/notice",
                json={"sections": _sections("notice", clause3="3. 资料永久保存。"), "note": "改条款"})
    assert r.status_code == 422 and r.json()["detail"]["locked"] == ["clause3"]
    # 槽位不齐、变量表外变量拒收
    assert km.post("/api/settings/templates/kinds/notice",
                   json={"sections": {"title": "x"}, "note": "缺段"}).status_code == 422
    r = km.post("/api/settings/templates/kinds/notice",
                json={"sections": _sections("notice", title="{{客户名}} {{合同金额}}"), "note": "加变量"})
    assert r.status_code == 422 and r.json()["detail"]["unknown"] == ["合同金额"]
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "template.kind.upload")
                       .order_by(AuditLog.id.desc())).first()
        assert a.result == "blocked" and "合同金额" not in a.detail and "资料永久" not in (a.detail or "")


def test_notice_clause_change_needs_business_owner(mem):  # noqa: F811
    km, lead = _c(("knowledge_admin",)), _c(("project_lead",))
    both = _c(("knowledge_admin", "project_lead"))
    new_clause = "3. 资料按约定保留期保存，到期或客户书面要求时删除，并出具删除记录。"
    body = {"sections": _sections("notice", clause3=new_clause), "note": "删除说明改为删除记录（法务已确认）",
            "clause_change": True}
    # 知识管理员不能批；同时是业务负责人的上传人也不能自批
    r = both.post("/api/settings/templates/kinds/notice", json=body)
    assert r.status_code == 201 and r.json()["clause_change"] is True
    assert both.post(f"/api/settings/templates/{r.json()['id']}/approve").status_code == 403
    v = km.post("/api/settings/templates/kinds/notice", json=body).json()
    assert km.post(f"/api/settings/templates/{v['id']}/approve").status_code == 403
    assert tk.render(None, "notice", SAMPLES["notice"])["clause3"] != new_clause       # 未批不生效
    assert lead.post(f"/api/settings/templates/{v['id']}/approve").status_code == 200
    assert tk.render(None, "notice", SAMPLES["notice"])["clause3"] == new_clause
    # 同类只停用同类：另一类的生效版不受影响
    a = km.post("/api/settings/templates/kinds/acceptance", json={"sections": _sections("acceptance"), "note": "首版"})
    lead.post(f"/api/settings/templates/{a.json()['id']}/approve")
    kinds = {x["kind"]: x["active"] for x in km.get("/api/settings/templates/kinds").json()["kinds"]}
    assert kinds["notice"] == v["id"] and kinds["acceptance"] == a.json()["id"]
    # 对比：逐段，锁定区改动标出
    cmp = km.get(f"/api/settings/templates/{v['id']}/compare").json()
    row = next(x for x in cmp["rows"] if x["part"].startswith("clause3"))
    assert row["changed"] and row["locked"] and cmp["base"] == "内置版"


@pytest.mark.parametrize("kind,values", [
    ("notice", {**SAMPLES["notice"], "保存期限": 25}),
    ("notice", {**SAMPLES["notice"], "保存期限": -1}),
    ("notice", {**SAMPLES["notice"], "数据保护等级": "绝密"}),
    ("notice", {**SAMPLES["notice"], "处置方式": "出售"}),
    ("notice", {**SAMPLES["notice"], "客户名": ""}),
    ("notice", {**SAMPLES["notice"], "资料范围": "x" * 201}),
    ("notice", {**SAMPLES["notice"], "合同金额": "1"}),
    ("disposal", {k: v for k, v in SAMPLES["disposal"].items() if k != "保存期限"}),
])
def test_variable_out_of_range_422(kind, values):
    with pytest.raises(tk.KindError) as e:
        tk.render(None, kind, values)
    assert e.value.status == 422


def test_months_from_retention_single_source():
    p = Project(code="X", service="s", industry="i", tier="standard")
    assert tk.months(p) == 6                         # 保留期定案前保持 6 个月默认
    p.retention_months = 12
    assert tk.months(p) == 12


def test_notice_builtin_text_unchanged_and_usage_counted(mem):  # noqa: F811
    """无模板时告知书逐字同原写死文本；下载记下所用版本号，公司模板页按项目数计“在用”。"""
    code = _new_project()
    user = create_user(("consultant",), {code: "manager"})
    c = logged_in_client(app, user)
    r = c.get(f"/api/projects/{code}/kickoff-pack/notice")
    assert r.status_code == 200, r.text
    assert _paras(r.content) == [
        f"{code} 客户数据授权与告知书（待法务）",
        "【待法务】正式模板待法务定稿（issue #767 第 3 项），本稿用现有告知条款，签署前替换。",
        *(f"{n}. {p}" for n, p in enumerate(tk.NOTICE_POINTS, 1)),
        "授权人（客户）签字：____________　日期：____________"]
    km, lead = _c(("knowledge_admin",)), _c(("project_lead",))
    v = km.post("/api/settings/templates/kinds/notice", json={"sections": _sections("notice"), "note": "首版"}).json()
    lead.post(f"/api/settings/templates/{v['id']}/approve")
    # 整套跑时库是共享的、内存存储每测重置，别的测试留下的审计可能引用同一版本号：按增量断言
    base = km.get("/api/settings/templates/kinds").json()["usage"].get(str(v["id"]), 0)
    assert c.get(f"/api/projects/{code}/kickoff-pack/notice").status_code == 200
    assert c.get(f"/api/projects/{code}/kickoff-pack/notice").status_code == 200    # 同一项目只算一个
    versions = km.get("/api/settings/templates").json()["versions"]
    assert next(x for x in versions if x["id"] == v["id"])["used_by"] == base + 1
    assert km.get("/api/settings/templates/kinds").json()["usage"][str(v["id"])] == base + 1
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "template.kind.use", AuditLog.project_code == code)
                       .order_by(AuditLog.id.desc())).first()
        assert '"version": %d' % v["id"] in a.detail and "BANK" not in a.detail.replace(code, "")
        assert kickoff_pack.notice_values(db.scalar(select(Project).where(Project.code == code)))["保存期限"] == 6


def test_disposal_and_acceptance_builtin_text_unchanged():
    p = Project(code="MFG-C", service="s", industry="i", tier="standard", retention_months=6)
    inv = {"retention": {"retention_months": 6, "accepted_on": None, "deletion_due_on": None},
           "ledger": [], "items": []}
    paras = _paras(disposal.export_docx(p, inv))
    assert paras[0] == "MFG-C 数据处置确认书"
    assert "保留期：验收后 6 个月；验收日 未登记；到期删除日 验收登记后确定。" in paras
    assert paras[-2:] == ["甲方（客户）代表：____________　日期：____________",
                          "乙方（咨询方）项目经理：____________　日期：____________"]
    from app.project import acceptance_check
    paras = _paras(acceptance_check.export_docx(p, {"deliverables": [], "criteria": []}))
    assert paras[0] == "MFG-C 项目验收单" and "三、签字" in paras
    assert "本单只记录交付与验收事实，不构成任何测评或认证意见。" in paras[1]


def test_text_template_has_no_word_trial(mem):  # noqa: F811
    km = _c(("knowledge_admin",))
    v = km.post("/api/settings/templates/kinds/scope_confirm",
                json={"sections": _sections("scope_confirm"), "note": "首版"}).json()
    assert km.get(f"/api/settings/templates/{v['id']}/trial").status_code == 409
    assert km.get("/api/settings/templates").json()["active"] is None     # Word 母版生效版不受文本模板影响


def test_kinds_roles(mem):  # noqa: F811
    code = _new_project()
    pm = _c((), {code: "manager"})
    body = pm.get("/api/settings/templates/kinds").json()
    assert body["mode"] == "readonly" and len(body["kinds"]) == 9
    notice = next(k for k in body["kinds"] if k["kind"] == "notice")
    assert notice["clause_change"] and len(notice["variables"]) == 5 and "clause1" in notice["locked"]
    assert pm.post("/api/settings/templates/kinds/notice", json={"sections": {}, "note": "x"}).status_code == 403
    for roles in (("project_lead",), ("knowledge_expert",), ("sys_admin",)):
        c = _c(roles)
        st = c.post("/api/settings/templates/kinds/notice", json={"sections": _sections("notice"), "note": "x"})
        assert st.status_code == 403
    assert _c(("sys_admin",)).get("/api/settings/templates/kinds").status_code == 403
    assert _c(("knowledge_admin",)).post("/api/settings/templates/kinds/nope",
                                         json={"sections": {}, "note": "x"}).status_code == 404
