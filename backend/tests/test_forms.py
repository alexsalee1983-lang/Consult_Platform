"""四期 A14：D1、D2 表单与自动成稿——表单定义可读、填表程序成稿（大纲 + 第 1 版）、空字段段落去掉、
资质边界固定段、必填与未知字段 422、已有正文 409、机密级整份拦截不留半份、严格保护占位符、审计不记原文。"""

import pytest
from sqlalchemy import select

from app.main import app
from app.models import AuditLog, Deliverable, Project
from app.core.db import SessionLocal
from app.project import forms

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project

D1_VALUES = {
    "goal": "建立 SOC 运营体系，覆盖监测、响应和值班。",
    "period": "2027-01-05   至 2027-03-31",
    "in_scope": "- 现状评估\n运营体系设计\n\n",
    "out_of_scope": "等保测评\n系统集成实施",
    "milestones": "启动｜1 月｜启动包\n调研｜2 月｜调研包",
    "frameworks": "SOC 能力框架\n等保 2.0",
    "survey_methods": "访谈\n文档审阅",
    "deliverables": "现状评估报告｜2 月底｜客户安全部负责人｜书面确认",
    "roles": "项目经理：统筹",
    "escalation": "项目经理\n双方项目负责人",
    "client_materials": "安全运营制度\n值班记录模板",
    "risks": "访谈排期紧｜提前锁定时间",
    "change_control": "书面提出，双方项目负责人确认后执行。",
    "agenda": "介绍范围\n确认计划",
}
D1_TITLES = ["项目概况", "范围确认", "工作方法与方法论", "工作分解与里程碑", "交付件清单与验收", "组织与沟通",
             "客户配合事项", "风险与变更管理", "客户数据保护安排", "启动会议程与下一步"]


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    yield code, c
    c.__exit__(None, None, None)


def test_repo_forms_are_valid():
    for code in ("D1",):
        f = forms.load_form(code)
        assert f is not None and f.code == code and f.sections
    assert forms.load_form("D4") is None and forms.load_form("../x") is None
    assert "不出具" in forms.load_form("D1").sections[1].fixed          # 资质边界固定写入


def test_get_form_and_submit_d1(proj):
    code, c = proj
    r = c.get(f"{_base(code, 'D1')}/form")
    assert r.status_code == 200 and r.json()["writable"] is True
    keys = [f["key"] for s in r.json()["sections"] for f in s["fields"]]
    assert "out_of_scope" in keys and "escalation" in keys and "next_steps" in keys
    fields = {f["key"]: f for s in r.json()["sections"] for f in s["fields"]}
    assert fields["frameworks"]["default"] == "SOC 能力框架\n等保 2.0\n行业要求"        # 按产品配置预填
    assert fields["deliverables"]["default"].splitlines()[0].startswith("D1 启动包｜")   # A28：表格行
    assert fields["goal"]["default"] == ""
    data = next(s for s in r.json()["sections"] if s["title"] == "客户数据保护安排")
    assert "不收集" in data["fixed"] and "标准保护" in data["fixed"] and "严格保护" not in data["fixed"]
    assert c.get(f"{_base(code, 'D4')}/form").status_code == 404

    r = c.post(f"{_base(code, 'D1')}/form", json={"values": D1_VALUES})
    assert r.status_code == 201, r.text
    d = r.json()
    assert [s["title"] for s in d["sections"]] == D1_TITLES
    assert all(s["current_version"] == 1 for s in d["sections"])
    body = c.get(f"{_base(code, 'D1')}/sections/2").json()["body"]
    assert "- 现状评估\n- 运营体系设计" in body and "- 等保测评" in body
    assert "前提与依赖" not in body                                    # 没填的段落整段去掉
    assert body.endswith("不出具认证结论、等级保护测评结论或商用密码应用安全性评估结论。")
    # 负责人 11-28：成稿格式统一——小节编号连续（没填的小节不占号）、列表和表格前有引导句、不用加粗伪标题
    assert body.startswith("# 2.1 服务范围\n\n本项目服务范围包括：\n\n- 现状评估")
    assert "# 2.2 不包含事项\n\n以下事项不在本项目范围内：" in body and "# 2.3 服务性质说明\n\n本项目提供差距分析" in body
    for seq in range(1, 11):
        assert "**" not in c.get(f"{_base(code, 'D1')}/sections/{seq}").json()["body"], seq
    s1 = c.get(f"{_base(code, 'D1')}/sections/1").json()
    assert "2027-01-05 至 2027-03-31" in s1["body"] and "{" not in s1["body"]
    assert s1["versions"][0]["note"] == forms.NOTE
    s6 = c.get(f"{_base(code, 'D1')}/sections/6").json()["body"]
    assert "# 6.2 问题升级路径\n\n项目问题按以下顺序逐级升级：\n\n- 项目经理\n- 双方项目负责人" in s6
    s9 = c.get(f"{_base(code, 'D1')}/sections/9").json()["body"]       # 顾问没填另行约定，固定段仍写入
    assert s9.startswith("# 9.1 数据保护承诺\n\n无论哪种保护等级") and "保留 6 个月" in s9 and "严格保护" not in s9
    assert "# 9.2 资料保留与删除\n\n本项目按标准保护处理" in s9
    s10 = c.get(f"{_base(code, 'D1')}/sections/10").json()["body"]
    assert "会后行动" not in s10                                       # 没填的会后行动整段去掉

    assert c.get(f"{_base(code, 'D1')}/form").json()["writable"] is False
    r = c.post(f"{_base(code, 'D1')}/form", json={"values": D1_VALUES})
    assert r.status_code == 409 and "编辑器" in r.json()["detail"]   # 已有正文不覆盖
    with SessionLocal() as db:
        logs = list(db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                      AuditLog.action == "deliverable.write")))
    assert len(logs) == 10 and all("SOC 运营体系" not in str(x.detail) for x in logs)


def test_d2_has_no_form(proj):
    """五期 A58：D2 改为程序按生成依据生成三件（app/project/d2pack.py），不再有表单入口。"""
    code, c = proj
    assert c.get(f"{_base(code, 'D2')}/form").status_code == 404
    assert c.post(f"{_base(code, 'D2')}/form", json={"values": {"documents": "组织架构图"}}).status_code == 404
    assert forms.load_form("D2") is None and forms.load_form("D2", "SOC") is None


def test_validation(proj):
    code, c = proj
    r = c.post(f"{_base(code, 'D1')}/form", json={"values": {"goal": "目标"}})
    assert r.status_code == 422 and "不包含项" in r.json()["detail"]
    r = c.post(f"{_base(code, 'D1')}/form", json={"values": {**D1_VALUES, "evil": "x"}})
    assert r.status_code == 422 and "evil" in r.json()["detail"]
    r = c.post(f"{_base(code, 'D1')}/form", json={"values": {**D1_VALUES, "period": "x" * 201}})
    assert r.status_code == 422
    r = c.post(f"{_base(code, 'D1')}/form", json={"values": {**D1_VALUES, "goal": "{in_scope}"}})
    assert r.status_code == 201                                       # 用户填的花括号原样写入，不再展开
    assert c.get(f"{_base(code, 'D1')}/sections/1").json()["body"].startswith("# 1.1 项目目标\n\n{in_scope}")


def test_guard_blocks_whole_form(proj):
    code, c = proj
    r = c.post(f"{_base(code, 'D1')}/form", json={"values": {**D1_VALUES, "agenda": "核心交换机管理口令 Abc@12345"}})
    assert r.status_code == 422
    d = c.get(_base(code, "D1")).json()
    assert d["sections"] == [] and d["revision"] == 0                 # 整份拦下，不留半份


def test_strict_needs_placeholders():
    strict = _new_project("strict")
    user = create_user(("consultant",), {strict: "manager"})
    with logged_in_client(app, user) as c:
        assert c.post(f"/api/projects/{strict}/consents",
                      json={"doc_ref": "计划-01", "signed_on": "2026-01-05"}).status_code == 201
        r = c.post(f"{_base(strict, 'D1')}/form", json={"values": {**D1_VALUES, "goal": "江北农商银行 SOC 建设"}})
        assert r.status_code == 422 and r.json()["detail"]["kinds"] == ["机构名称"]
        assert c.post(f"{_base(strict, 'D1')}/form", json={"values": D1_VALUES}).status_code == 201
        s9 = c.get(f"{_base(strict, 'D1')}/sections/9").json()["body"]   # 严格保护固定段按档位写入
        assert "严格保护" in s9 and "摘要卡" in s9 and "标准保护" not in s9


def test_signed_refused(proj):
    code, c = proj
    with SessionLocal() as db:
        db.scalar(select(Deliverable).join(Project).where(Project.code == code, Deliverable.code == "D1")).status = "signed"
        db.commit()
    assert c.post(f"{_base(code, 'D1')}/form", json={"values": D1_VALUES}).status_code == 409


def test_d1_ten_chapters_fixed_paragraphs():
    f = forms.load_form("D1")
    assert [s.title for s in f.sections] == D1_TITLES
    data = f.sections[8]
    assert set(data.fixed_by_tier) == {"standard", "strict"}
    for word in ("口令", "密钥", "漏洞细节", "拓扑", "IP 地址规划", "个人信息样本"):
        assert word in data.fixed                                     # 机密级五类与合同条款一致
    assert "摘要卡" in data.fixed_by_tier["strict"] and "6 个月" in data.fixed_by_tier["standard"]
    for s in f.sections:                                              # 资质边界：不出现结论性用语
        for text in (s.fixed, *s.fixed_by_tier.values()):
            assert "测评结论" not in text.replace("等级保护测评结论", "")


def test_bad_definition_rejected():
    with pytest.raises(ValueError):
        forms._parse({"code": "D1", "sections": [{"title": "甲", "fields": [{"key": "a", "prefill": "x"}],
                                                  "template": "{a}"}]}, "D1")
    with pytest.raises(ValueError):
        forms._parse({"code": "D1", "sections": [{"title": "甲", "fixed_by_tier": {"gold": "x"}}]}, "D1")
    with pytest.raises(ValueError):
        forms._parse({"code": "D1", "sections": [{"title": "甲", "fields": [{"key": "a"}], "template": "{b}"}]}, "D1")
    with pytest.raises(ValueError):
        forms._parse({"code": "D1", "sections": [{"title": "甲", "fields": [{"key": "a", "type": "x"}],
                                                  "template": "{a}"}]}, "D1")
    with pytest.raises(ValueError):
        forms._parse({"code": "D2", "sections": []}, "D1")
    with pytest.raises(ValueError):          # A28：表格要写 columns
        forms._parse({"code": "D1", "sections": [{"title": "甲", "fields": [{"key": "a", "type": "table"}],
                                                  "template": "{a}"}]}, "D1")


D1_HUMAN = {"goal": "建立 SOC 运营体系。", "in_scope": "现状评估\n运营体系设计", "out_of_scope": "等保测评"}


def test_d1_a28_simplified_prefill_and_tables(proj):
    """A28①：必填只留 5 项；周期、里程碑、角色、交付件按项目预填，其余按公司标准写法预填；表格字段成稿为表格。"""
    code, c = proj
    form = c.get(f"{_base(code, 'D1')}/form").json()
    fields = {f["key"]: f for s in form["sections"] for f in s["fields"]}
    assert {k for k, f in fields.items() if f["required"]} == {"goal", "period", "in_scope", "out_of_scope", "roles"}
    assert fields["period"]["default"].startswith("共 12 周")
    assert fields["milestones"]["type"] == "table" and fields["milestones"]["columns"] == ["阶段", "时间", "产出"]
    assert fields["milestones"]["default"].splitlines()[0] == "启动｜第 1 周｜启动包"
    assert fields["milestones"]["default"].splitlines()[-1] == "验收｜第 12 周｜高层汇报"
    assert fields["deliverables"]["default"].splitlines()[3] == "D4 现状评估报告｜第 5–7 周｜客户项目负责人｜书面确认"
    roles = fields["roles"]["default"].splitlines()
    assert roles[0].startswith("我方｜") and "（项目成员）" in roles[0] and roles[-1].startswith("客户方｜")
    for key in ("survey_methods", "acceptance", "communication", "escalation", "client_materials", "risks",
                "change_control", "agenda", "next_steps"):
        assert fields[key]["default"].strip(), key                    # 公司标准写法预填
    values = {k: f["default"] for k, f in fields.items()} | D1_HUMAN  # 顾问只填 3 项，其余用预填值
    r = c.post(f"{_base(code, 'D1')}/form", json={"values": values})
    assert r.status_code == 201, r.text
    s4 = c.get(f"{_base(code, 'D1')}/sections/4").json()["body"]
    assert s4.startswith("项目阶段划分与里程碑安排如下表所示。\n\n| 阶段 | 时间 | 产出 |\n| --- | --- | --- |\n| 启动 | 第 1 周 | 启动包 |")
    s8 = c.get(f"{_base(code, 'D1')}/sections/8").json()["body"]
    assert "| 风险 | 应对 |" in s8


def test_every_field_has_example(proj):
    """负责人 2026-11-26：每个输入框都要有填写示例给顾问参考（只用虚拟客户）。"""
    for code in ("D1",):
        form = forms.load_form(code)
        assert form is not None
        for f in form.fields():
            assert f.example.strip(), f"{code}.{f.key} 缺填写示例"
    code, c = proj
    fields = {f["key"]: f for s in c.get(f"{_base(code, 'D1')}/form").json()["sections"] for f in s["fields"]}
    assert "BANK-A" in fields["goal"]["example"]


def test_table_cells_normalized():
    f = forms.Field("t", "表", "table", columns=("甲", "乙"))
    form = forms.Form("D1", "x", (forms.Section("章", (f,), "{t}"),))
    [(_, body)] = forms.render(form, {"t": "a｜b｜c\n\n只有一格\n含|竖线｜x"})
    assert body.splitlines() == ["| 甲 | 乙 |", "| --- | --- |", "| a | b｜c |", "| 只有一格 |  |", "| 含\\|竖线 | x |"]
    with pytest.raises(forms.FormError):
        forms.render(form, {"t": "\n".join("x" for _ in range(51))})



def test_d1_kickoff_pptx_and_milestone_writeback(proj):
    """A28③：D1 成稿即可导出启动会 PPT（复用 A9），里程碑表回写项目“下一个里程碑”和总周数。"""
    import io

    from pptx import Presentation

    code, c = proj
    values = D1_VALUES | {"period": "共 10 周（起止日期以合同约定为准）",
                          "milestones": "启动｜第 1 周｜启动包、启动会\n调研｜第 2–4 周｜调研包"}
    r = c.post(f"{_base(code, 'D1')}/form", json={"values": values})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert p.next_milestone == "启动（第 1 周）：启动包、启动会" and p.total_weeks == 10
        logs = list(db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                      AuditLog.action == "project.plan_writeback")))
    assert len(logs) == 1 and "启动包" not in str(logs[0].detail)          # 审计不记正文
    r = c.get(f"{_base(code, 'D1')}/export?format=pptx")
    assert r.status_code == 200, r.text
    titles = [s.shapes.title.text for s in Presentation(io.BytesIO(r.content)).slides if s.shapes.title]
    for t in ("项目概况", "范围确认", "工作分解与里程碑", "组织与沟通", "启动会议程与下一步"):
        assert any(t in x for x in titles), t


def test_milestone_follows_phase():
    from app.project import stages

    body = "| 阶段 | 时间 | 产出 |\n| --- | --- | --- |\n| 启动 | 第 1 周 | 启动包 |\n| 调研 | 第 2–4 周 | 调研包 |\n" \
           "| 落地辅导 | 第 8 周 | 辅导记录 |"
    rows = stages.milestone_rows(body)
    assert rows == [("启动", "第 1 周", "启动包"), ("调研", "第 2–4 周", "调研包"), ("落地辅导", "第 8 周", "辅导记录")]
    assert stages.pick_milestone(rows, 0) == "启动（第 1 周）：启动包"
    assert stages.pick_milestone(rows, 2) == "落地辅导（第 8 周）：辅导记录"     # 分析段没有行，取下一段
    assert stages.pick_milestone(rows, 5) == ""
    assert stages.weeks_of("2027-01-05 至 2027-03-31") == 12 and stages.weeks_of("共 8 周") == 8
    assert stages.weeks_of("合同约定") is None


def test_d1_formal_order():
    """负责人 11-28：第 1 章先背景后目标、周期；第 9 章先写平台承诺，双方另行约定放最后。"""
    f = forms.load_form("D1")
    vals = {fl.key: fl.example for fl in f.fields()}
    body = dict(forms.render(f, vals))
    assert body["项目概况"].startswith("# 1.1 项目背景\n\n") and "# 1.2 项目目标" in body["项目概况"]
    s9 = body["客户数据保护安排"]
    assert s9.startswith("# 9.1 数据保护承诺\n\n") and "# 9.2 资料保留与删除" in s9
    assert "# 9.3 本项目特别约定\n\n运营值班记录" in s9


PRODUCT_FORMS = [(p, c) for p in ("soc", "ire", "dsm", "iso") for c in ("D1",)]   # 五期 A58 起 D2 无表单


def _product_form(prod: str, code: str) -> forms.Form:
    import yaml

    from app.products.config import catalog_dir
    path = catalog_dir() / "products" / "forms" / prod / f"{code}.yaml"
    return forms._parse(yaml.safe_load(path.read_text(encoding="utf-8")), code)


@pytest.mark.parametrize("prod,code", PRODUCT_FORMS)
def test_product_forms_load_and_render(prod, code):
    """四期 C15：SOC、IRE 的 D1、D2 产品表单能加载并成稿；章节与通用版一致、字段键是通用版的超集
    （里程碑回写、客户要求转定制项、Word 导入照常可用）；固定段逐字保留通用版；成稿过机密级检测；不出现结论性用语。"""
    from app.services import guard

    f, base = _product_form(prod, code), forms.load_form(code)
    assert [s.title for s in f.sections] == [s.title for s in base.sections]
    by_key = {x.key: x for x in f.fields()}
    for b in base.fields():
        x = by_key[b.key]
        assert (x.type, x.required, x.prefill, x.columns) == (b.type, b.required, b.prefill, b.columns), b.key
    for s, b in zip(f.sections, base.sections):
        assert s.fixed.startswith(b.fixed) and s.fixed_by_tier == b.fixed_by_tier, s.title
    for x in f.fields():
        assert x.example.strip(), f"{prod}/{code}.{x.key} 缺填写示例"
    for pick in ("example", "default"):
        vals = {x.key: (getattr(x, pick) or x.example) for x in f.fields()}
        for tier in forms.TIERS:
            chapters = forms.render(f, vals, tier)
            text = "\n".join(t + "\n" + b for t, b in chapters)
            assert "{" not in text and "**" not in text
            assert not guard.check(text).blocked, guard.check(text).summary()
            assert "测评结论" not in text.replace("等级保护测评结论", "")
            assert "认证结论" not in text.replace("不出具认证结论", "")
    assert set(by_key) > {b.key for b in base.fields()}                    # 有本产品专属字段
    base_defaults = {b.key: b.default for b in base.fields()}
    assert any(x.default and x.default != base_defaults.get(x.key) for x in f.fields())   # 默认值按产品改写


def test_load_form_by_product():
    """C15 接线：按项目产品先读 products/forms/<产品>/<编号>.yaml，没有就用通用版；产品码不合法按通用版。"""
    soc, ire, base = forms.load_form("D1", "SOC"), forms.load_form("D1", "IRE"), forms.load_form("D1")
    keys = lambda f: {x.key for x in f.fields()}  # noqa: E731
    assert "incident_summary" in keys(ire) and "incident_summary" not in keys(base)
    assert keys(soc) > keys(base) and keys(soc) != keys(ire)
    dsm = forms.load_form("D1", "DSM")
    assert "data_scope" in keys(dsm) and keys(dsm) > keys(base) and keys(dsm) != keys(soc)   # #1918 DSM 产品表单
    iso = forms.load_form("D1", "ISO")
    assert "isms_scope" in keys(iso) and keys(iso) > keys(base) and keys(iso) != keys(dsm)   # #1921 ISO 产品表单
    assert keys(forms.load_form("D1", "TRN")) == keys(base)          # 没有产品表单 → 通用版
    assert keys(forms.load_form("D1", "../soc")) == keys(base) and keys(forms.load_form("D1", "")) == keys(base)
    assert forms.load_form("D4", "SOC") is None


def test_form_api_uses_project_product(proj):
    code, c = proj                                     # _new_project 的服务产品是 SOC
    r = c.get(f"{_base(code, 'D1')}/form")
    keys = {f["key"] for s in r.json()["sections"] for f in s["fields"]}
    assert keys >= {x.key for x in forms.load_form("D1", "SOC").fields()}


def test_d1_fixed_text_uses_protection_level_terms() -> None:
    """六期 #1950：全产品 D1（通用版 + 各产品）的 YAML 与固定段不出现术语表 T01 禁用词（标准档/严格档/哪一档），
    统一用“标准保护/严格保护/无论哪种保护等级”。"""
    from app.products.config import catalog_dir

    root = catalog_dir() / "products" / "forms"
    paths = [root / "D1.yaml", *sorted(root.glob("*/D1.yaml"))]
    assert len(paths) > 1
    banned = ("标准档", "严格档", "哪一档", "标准数据档", "严格数据档")
    for p in paths:
        raw = p.read_text(encoding="utf-8")
        hits = [w for w in banned if w in raw]
        assert not hits, f"{p.relative_to(root)} 含禁用词 {hits}"
    base = forms.load_form("D1")
    fixed = "\n".join(s.fixed + "".join((s.fixed_by_tier or {}).values()) for s in base.sections)
    assert "无论哪种保护等级" in fixed and "按标准保护处理" in fixed and "按严格保护处理" in fixed
