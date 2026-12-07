"""六期 A100：新建项目 ① 合同导入——来源条款、交付件逐条对应、A 类存疑、初版主计划（虚拟客户 BANK-A）。"""
import secrets
from datetime import date

import pytest
from sqlalchemy import select

from app.agents import call
from app.core.db import SessionLocal
from app.core.permissions import PROJECT_LEAD
from app.main import app
from app.models import AuditLog, Job
from app.project import contract_plan, intake
from app.services import gateway, jobs

from .conftest import create_user, logged_in_client
from .test_form_import import fake_store  # noqa: F401  fixture

CONTRACT = """安全运营咨询服务合同（虚拟样例）
甲方：BANK-A
第一条 甲方为银行业金融机构，服务地域为中国大陆。
第二条 乙方提供安全运营体系建设咨询服务。
第三条 服务范围：评估甲方安全运营中心现状，对照行业监管要求进行差距分析，设计目标运营模型并编制配套制度与实施路线图。
不含 SIEM 产品选型与采购、分支机构现场调研。
第四条 交付件：现状评估与差距分析报告；运营体系设计方案及路线图；制度文件 3 份及表单；培训 1 次。
验收标准：现状评估与差距分析报告经甲方确认；运营体系设计方案及路线图经甲方评审通过；制度文件 3 份及表单经甲方评审通过。
第五条 服务期限：共 12 周，自 2027-01-04 起。
第六条 双方各指定项目负责人一名。
第七条 付款：启动 30%，D4 确认后 30%，验收后 40%。
"""
OUT = {
    "scope": "评估甲方安全运营中心现状，对照行业监管要求进行差距分析，设计目标运营模型并编制配套制度与实施路线图",
    "exclusions": "SIEM 产品选型与采购\n分支机构现场调研",
    "deliverables": ["现状评估与差距分析报告", "运营体系设计方案及路线图", "制度文件 3 份及表单", "培训 1 次"],
    "acceptance": ["现状评估与差距分析报告：经甲方确认", "运营体系设计方案及路线图：经甲方评审通过",
                   "制度文件 3 份及表单：经甲方评审通过"],
    "period": "共 12 周，自 2027-01-04 起",
    "payments": "启动 30%，D4 确认后 30%，验收后 40%",
    "goal": "建立集中监测、分级协同的安全运营体系",
}


@pytest.fixture()
def agent(monkeypatch):
    seen: list[str] = []

    def fake(db, code, message, **kw):
        seen.append(message)
        return call.Result(gateway.Completion(text="{}", model="m", demo=False), dict(OUT), "v", "standard")
    monkeypatch.setattr(intake.call, "call", fake)
    return seen


@pytest.fixture()
def lead():
    c = logged_in_client(app, create_user((PROJECT_LEAD,)))
    yield c
    c.close()


def _new(c) -> str:
    code = f"NP-{secrets.token_hex(3).upper()}"
    r = c.post("/api/projects", json={"code": code, "tier": "standard", "product": "SOC", "industry": "银行/金融",
                                      "intake": True, "weeks": 10})
    assert r.status_code == 201, r.text
    return code


def _run_job() -> None:
    with SessionLocal() as db:
        job = db.scalars(select(Job).where(Job.kind == intake.JOB_KIND).order_by(Job.id.desc())).first()
        jobs.run(db, job)


def _upload(c, code, presales: str | None = None):
    files = {"file": ("合同.txt", CONTRACT.encode(), "text/plain")}
    if presales is not None:
        files["presales"] = ("售前纪要.txt", presales.encode(), "text/plain")
    return c.post(f"/api/projects/{code}/intake/basis", data={"basis_kind": "contract"}, files=files)


def test_units():
    assert [contract_plan.cn_number(x) for x in ("三", "十", "十二", "二十一", "7", "x")] == [3, 10, 12, 21, 7, None]
    cl = contract_plan.clauses(CONTRACT)
    assert [n for n, _ in cl] == [1, 2, 3, 4, 5, 6, 7]
    assert contract_plan.clause_of("共 12 周，自 2027-01-04 起", cl) == 5
    dl = [{"code": f"D{i}", "title": t} for i, t in enumerate(
        ["启动包", "调研包", "事实清单", "现状评估报告", "设计方案", "制度文件包", "实施路线图", "结项汇报"], 1)]
    assert contract_plan.map_codes("现状评估与差距分析报告", dl) == ["D4"]
    assert contract_plan.map_codes("运营体系设计方案及路线图", dl) == ["D5", "D7"]
    assert contract_plan.map_codes("制度文件 3 份及表单", dl) == ["D6"]
    assert contract_plan.map_codes("培训 1 次", dl) == []
    assert contract_plan.map_codes("运营体系设计方案", dl[:4]) == []          # 产品里没有的代号不用


def test_bank_a_contract_sources_items_confirm_and_plan(lead, fake_store, agent):  # noqa: F811
    code = _new(lead)
    assert _upload(lead, code).status_code == 202
    _run_job()
    assert not any(k.endswith("basis.txt") for k in fake_store)               # 原文抽取后删除
    st = lead.get(f"/api/projects/{code}/intake").json()
    f = st["card"]["fields"]
    # 要点卡逐字段标来源条款
    assert f["scope"]["source"] == "合同第 3 条"
    assert f["exclusions"]["source"] == "合同第 3 条"
    assert f["deliverables"]["source"] == "合同第 4 条"
    assert f["acceptance"]["source"] == "合同第 4 条"
    assert f["period"]["source"] == "合同第 5 条"
    assert f["payments"]["source"] == "合同第 7 条"
    assert f["goal"]["source"] == "合同"                                       # 条款里找不到原文：只标依据
    # 合同 4 条交付件逐条落表，“培训 1 次”标项目管理任务
    items = st["items"]
    assert [x["name"] for x in items] == OUT["deliverables"]
    assert [x["mapped_to"] for x in items] == ["D4", "D5 + D7", "D6", "项目管理任务"]
    assert items[0]["acceptance"] == "经甲方确认" and items[3]["acceptance"] == "" and items[3]["pm_task"]
    # 存疑自动进“请您确认”A 类
    conf = st["kickoff_confirm"]
    assert len(conf) == 1 and conf[0]["category"] == "A" and "培训 1 次" in conf[0]["item"]
    # 初版主计划：12 周、自合同起始日排
    plan = st["plan"]
    assert plan["weeks"] == 12 and plan["start"] == "2027-01-04" and plan["maturity"] == "半成品"
    d4 = next(r for r in plan["rows"] if r["code"] == "D4")
    d1 = next(r for r in plan["rows"] if r["code"] == "D1")
    assert d1["draft_on"] == "2027-01-04"
    # 改合同周期后主计划起草日随之变
    fields = {k: {"value": v["value"], "state": "verified" if v["value"] else "unstated"} for k, v in f.items()}
    fields["period"] = {"value": "共 24 周，自 2027-01-04 起", "state": "verified"}
    r = lead.put(f"/api/projects/{code}/intake/card", json={"fields": fields, "checked": False})
    assert r.status_code == 200, r.text
    plan2 = lead.get(f"/api/projects/{code}/intake").json()["plan"]
    d4b = next(r for r in plan2["rows"] if r["code"] == "D4")
    assert plan2["weeks"] == 24 and d4b["draft_on"] > d4["draft_on"]
    assert date.fromisoformat(d4b["due_on"]) > date.fromisoformat(d4["due_on"])
    # 审计不记合同原文
    with SessionLocal() as db:
        details = " ".join(a.detail or "" for a in db.scalars(select(AuditLog).where(AuditLog.project_code == code)))
    assert "差距分析" not in details and "培训" not in details


def test_presales_optional_goes_with_contract_then_deleted(lead, fake_store, agent):  # noqa: F811
    code = _new(lead)
    assert _upload(lead, code, presales="售前沟通：客户希望先摸清告警分级现状。").status_code == 202
    _run_job()
    assert contract_plan.PRESALES_MARK in agent[-1] and "告警分级" in agent[-1]
    assert not any(k.endswith("basis.txt") for k in fake_store)
    # 售前材料不算合同条款
    assert [n for n, _ in contract_plan.clauses(f"第一条 甲\n{contract_plan.PRESALES_MARK}\n第九条 乙")] == [1]


def test_presales_guard_blocks(lead, fake_store, agent):  # noqa: F811
    code = _new(lead)
    r = _upload(lead, code, presales="核心交换机口令 password=Abc12345!x")
    assert r.status_code == 422, r.text


def test_plan_falls_back_to_project_weeks_and_non_member_404(lead, fake_store):  # noqa: F811
    code = _new(lead)
    st = lead.get(f"/api/projects/{code}/intake").json()
    assert st["items"] == [] and st["kickoff_confirm"] == []
    assert st["plan"]["weeks"] == 10 and st["plan"]["weeks_source"] == "立项周数" and st["plan"]["rows"]
    other = logged_in_client(app, create_user(("consultant",)))
    try:
        assert other.get(f"/api/projects/{code}/intake").status_code == 404
    finally:
        other.close()
