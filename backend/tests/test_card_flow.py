"""五期 A77：合同要点卡驱动 D1 / D2 预填（补 A32 下游；docs/交付链输入输出方案.md 4.1）。

- D1 表单：有已核对要点卡时按卡预填（正式卡优先，先行启动临时卡也用但标来源）；“待与客户澄清”的有 A40 回填答案用答案，
  否则留空并提示；“合同未写明”的回落到产品默认预填；没有卡时行为不变；表单带 card 供前端隐藏“按合同生成”。
- 要点卡出新版本并核对后，已写正文的 D1、D2 标“需更新”（复用 loops.on_upstream_change）。
- D2 调研包按范围与不包含项取评估域（D1 已签以 D1 为准，读不出时用要点卡）。
"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import ContractCard, Project, User
from app.project import contract_checks, d2pack, intake

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project
from .test_forms import D1_VALUES


def _v(value: str, state: str = "verified") -> dict:
    return {"value": value, "state": state, "source": "合同"}


CARD = {
    "goal": _v("建立 BANK-A 安全运营体系，形成 12 个月路线图"),
    "scope": _v("安全运营现状评估\n运营流程设计"),
    "exclusions": _v("等级保护测评\n安全设备采购"),
    "period": _v("2027-01-05 至 2027-03-31"),
    "acceptance": _v("", "unstated"),
    "requirements": _v("D4 称呼待定", "clarify"),
    "deliverables": _v("D4 现状评估报告\n运营手册"),
    "roles": _v("客户方：信息科技部安全负责人\n甲方：运维科长"),
}


def _card(code: str, fields: dict, version: int = 1, provisional: bool = False, status: str = "checked") -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(ContractCard(project_id=p.id, version=version, provisional=provisional, basis_kind="manual",
                            status=status, fields=fields, created_by="t"))
        db.commit()


def _form(code: str) -> tuple[dict, dict]:
    user = create_user(("consultant",), {code: "member"})
    form = logged_in_client(app, user).get(f"{_base(code, 'D1')}/form").json()
    return form, {f["key"]: f for s in form["sections"] for f in s["fields"]}


def test_no_card_unchanged():
    code = _new_project()
    form, f = _form(code)
    assert form["card"] is None
    assert f["goal"]["default"] == "" and f["period"]["default"].startswith("共 12 周")


def test_draft_card_ignored():
    code = _new_project()
    _card(code, CARD, status="draft")
    form, f = _form(code)
    assert form["card"] is None and f["goal"]["default"] == ""


def test_d1_prefilled_from_checked_card():
    code = _new_project()
    _card(code, CARD)
    form, f = _form(code)
    assert form["card"] == {"version": 1, "provisional": False}
    assert f["goal"]["default"] == CARD["goal"]["value"] and "合同要点卡（第 1 版）" in f["goal"]["hint"]
    assert f["in_scope"]["default"] == "安全运营现状评估\n运营流程设计"
    assert f["out_of_scope"]["default"] == "等级保护测评\n安全设备采购"
    assert f["period"]["default"] == "2027-01-05 至 2027-03-31"
    # 合同未写明：回落到公司标准写法
    assert f["acceptance"]["default"].startswith("每份交付件提交后 5 个工作日内")
    # 待与客户澄清且没有回填答案：留空并提示
    assert f["client_requirements"]["default"] == "" and "待与客户澄清" in f["client_requirements"]["hint"]
    # 交付件：对上产品交付件的沿用产品那一行，对不上的按卡写一行
    rows = f["deliverables"]["default"].splitlines()
    assert rows[0] == "D4 现状评估报告｜第 5–7 周｜客户项目负责人｜书面确认"
    assert rows[1] == "运营手册｜｜客户项目负责人｜书面确认"
    # 角色：我方按项目成员，客户方取卡
    roles = f["roles"]["default"].splitlines()
    assert roles[0].startswith("我方｜")
    assert "客户方｜信息科技部安全负责人｜" in roles and "客户方｜运维科长｜" in roles
    assert not any("待填" in r for r in roles)


def test_provisional_card_marked_and_formal_preferred():
    code = _new_project()
    _card(code, {"goal": _v("临时目标")}, version=1, provisional=True)
    form, f = _form(code)
    assert form["card"] == {"version": 1, "provisional": True}
    assert f["goal"]["default"] == "临时目标" and "先行启动" in f["goal"]["hint"]
    _card(code, {"goal": _v("正式目标")}, version=2)
    form, f = _form(code)
    assert form["card"]["provisional"] is False and f["goal"]["default"] == "正式目标"


def test_clarify_answer_from_a40_backfill():
    code = _new_project()
    _card(code, CARD)
    qs = [{"id": f"q{i}", "field": f, "label": f, "ask": f"问 {f}", "affects": [], "options": [
        {"text": "选项甲", "recommended": True}, {"text": "选项乙", "recommended": False}]}
        for i, f in enumerate(("client_requirements", "acceptance", "goal", "period"))]
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        me = db.scalar(select(User).where(User.username == create_user(("consultant",), {code: "manager"})[0]))
        contract_checks.record_answers(db, me, p, qs, {
            "filled": [{"question": "q0", "answer": "D4 统一称安全运营中心", "source": "纪要"},
                       {"question": "q1", "answer": "每份交付件 3 个工作日内书面确认", "source": "纪要"}],
            "defaulted": [{"question": "q3", "answer": "默认工期"}],
            "confirm": [{"question": "q2", "answer": "含糊答案", "reason": "含糊"}]})
        db.commit()
    _, f = _form(code)
    assert f["client_requirements"]["default"] == "D4 统一称安全运营中心"
    assert "澄清" in f["client_requirements"]["hint"]
    assert f["acceptance"]["default"] == "每份交付件 3 个工作日内书面确认"
    assert f["goal"]["default"] == CARD["goal"]["value"]             # 需确认的答案不回填，已核对的不覆盖
    assert f["period"]["default"] != "默认工期"                       # 按默认写法的不算


def test_new_card_version_marks_d1_d2_stale():
    code = _new_project()
    user = create_user(("consultant",), {code: "manager"})
    c = logged_in_client(app, user)
    assert c.post(f"{_base(code, 'D1')}/form", json={"values": D1_VALUES}).status_code == 201
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.intake = True
        db.commit()
    _card(code, {k: _v("x") for k in intake.FIELD_KEYS})
    _card(code, {}, version=2, status="draft")
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        me = db.scalar(select(User).where(User.username == user[0]))
        intake.save_card(db, me, p, {k: _v("y") for k in intake.FIELD_KEYS}, checked=True)
        p = db.scalar(select(Project).where(Project.code == code))
        d1 = next(d for d in p.deliverables if d.code == "D1")
        assert d1.sections and all(s.stale_reason == intake.UPSTREAM for s in d1.sections if s.current_version)


def test_d2_scope_from_card_and_d1():
    code = _new_project()
    _card(code, {"scope": _v("运营流程设计"), "exclusions": _v("组织与人员 不在本次评估")})
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert d2pack.scope(db, p) == ("运营流程设计", "组织与人员 不在本次评估", "合同要点卡")
        out = d2pack.excluded_domains(db, p, {"流程", "组织与人员", "技术平台与数据源"})
        assert out == {"组织与人员", "技术平台与数据源"}               # 范围点名了“流程”：只留流程
    user = create_user(("consultant",), {code: "manager"})
    c = logged_in_client(app, user)
    values = {**D1_VALUES, "in_scope": "流程\n技术平台与数据源", "out_of_scope": "等保测评"}
    assert c.post(f"{_base(code, 'D1')}/form", json={"values": values}).status_code == 201
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        next(d for d in p.deliverables if d.code == "D1").status = "signed"
        db.commit()
        sc = d2pack.scope(db, p)
        assert sc[2] == "D1 启动包" and "技术平台与数据源" in sc[0] and "等保测评" in sc[1]   # D1 已签以 D1 为准
        assert d2pack.excluded_domains(db, p, {"流程", "组织与人员", "技术平台与数据源"}) == {"组织与人员"}
