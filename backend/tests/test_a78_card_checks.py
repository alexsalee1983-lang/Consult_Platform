# ruff: noqa: F811  （fixture 从 test_intake 导入后作参数用）
"""五期 A78：要点卡与澄清（审计第三节第 1、5、8、11、18、20 条）。

- A40 规则检查后端读库内已核对要点卡，A32 键 → checks.yaml 键、英文状态码 → 中文状态；行业取立项、授权与经验积累取授权台账。
- 澄清答案落库：明确的、按默认写法的记成已处理的决定记录；含糊或冲突的发范围确认卡。
- 档位、保留期、经验积累单一真源：卡与项目档位不一致发卡、不自动改档（严格档不被放宽）；保留期默认取卡；经验积累只读台账。
- 补充协议与最新已核对卡逐字段比对；保密条款核对完成后转定制项；multifile 只读已核对卡的 value。
虚拟客户数据。
"""
from datetime import date

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Confirmation, ContractCard, Customization, Project, User
from app.project import contract_checks as cc
from app.project import intake, multifile, requirements

from .test_form_import import fake_store  # noqa: F401  fixture
from .test_intake import _new, _run_job, _sign_auths, _upload, agent, lead  # noqa: F401,F811  fixture

FULL = {
    "goal": "建立安全运营体系，摸清现状并给出整改优先级", "scope": "总部安全运营中心",
    "exclusions": "测评、渗透测试、设备采购", "deliverables": "D1、D2、D3、D4、D5、D6、D7、D8",
    "acceptance": "按 D1 清单逐项提交，客户书面签收即验收", "period": "2027-01-04 至 2027-03-29",
    "milestones": "启动、调研、分析、设计、验收", "payments": "首付 30%；D4 签收后 40%；终验后 30%",
    "amount": "40 万元", "consult_tier": "标准", "scale": "1 个机构、8 个系统、5 个受访部门",  # #1090 C10
    "tier": "标准档", "retention": "按告知模板默认保留期", "experience": "同意",
    "requirements": "无", "confidentiality": "已签保密协议", "roles": "信息科技部负责人对接",
}


def _fields(**over: str | tuple[str, str]) -> dict:
    out = {}
    for k in intake.FIELD_KEYS:
        v = over.get(k, FULL[k])
        value, state = v if isinstance(v, tuple) else (v, "verified")
        out[k] = {"value": value, "state": state}
    return out


def _save(c, code: str, **over) -> dict:
    r = c.put(f"/api/projects/{code}/intake/card", json={"fields": _fields(**over), "checked": True})
    assert r.status_code == 200, r.text
    return r.json()


def _db_project(db, code: str) -> Project:
    return db.scalar(select(Project).where(Project.code == code))


def _cards(db, p: Project) -> list[Confirmation]:
    return list(db.scalars(select(Confirmation).where(Confirmation.project_id == p.id).order_by(Confirmation.id)))


# ---- 第 1 条：A40 读库内要点卡并对齐 A32 字段与状态 ----

def test_all_verified_card_raises_no_spurious_questions(lead):
    code = _new(lead)
    _sign_auths(lead, code, ("annex3", "annex1", "deid_consent"))
    _save(lead, code)
    with SessionLocal() as db:
        ev = cc.evaluate(db, _db_project(db, code))
    assert ev["questions"] == [] and ev["todo"] == [] and not ev["blocked"]


def test_clarify_state_raises_question_and_body_card_ignored(lead):
    code = _new(lead)
    _sign_auths(lead, code, ("annex3", "annex1", "deid_consent"))
    _save(lead, code, scope=("总部安全运营中心，分行待定", "clarify"))
    r = lead.post(f"/api/projects/{code}/contract/check", json={"card": {"goal": {"value": "", "status": "合同未写明"}}})
    if r.status_code == 403:          # 咨询业务负责人不是业务角色时，直接调服务
        with SessionLocal() as db:
            body = cc.evaluate(db, _db_project(db, code))
    else:
        body = r.json()
    assert [q["field"] for q in body["questions"]] == ["in_scope"]      # 前端传的卡不再算数


def test_ledger_drives_kb_consent_and_authorizations(lead):
    code = _new(lead)
    _save(lead, code)                                                     # 授权台账还没登记
    with SessionLocal() as db:
        ev = cc.evaluate(db, _db_project(db, code))
    assert "kb_consent" in [q["field"] for q in ev["questions"]]
    assert "authorizations" in [t["field"] for t in ev["todo"]]


# ---- 第 5 条：澄清答案落库 ----

def test_answers_recorded_as_decisions_and_confirm_card(lead):
    code = _new(lead)
    _sign_auths(lead, code, ("annex3", "annex1", "deid_consent"))
    _save(lead, code, scope=("待定", "clarify"), exclusions=("", "unstated"), roles=("", "unstated"))
    with SessionLocal() as db:
        p = _db_project(db, code)
        user = db.scalar(select(User).where(User.username == intake.latest(db, p).checked_by))
        qs = cc.evaluate(db, p)["questions"]
        assert {"in_scope", "out_of_scope", "roles"} <= {q["field"] for q in qs}
        by = {q["field"]: q for q in qs}
        answers = [{"question": by["in_scope"]["id"], "option": 1},
                   {"question": by["out_of_scope"]["id"], "text": "客户说再看看", "clear": False}]
        out = cc.answer(db, user, p, answers, [], list(cc.GATES))
        assert out["filled"] and out["confirm"]
        rows = _cards(db, p)
        done = [c for c in rows if c.status == "resolved" and c.subject.startswith("clarify:in_scope:")]
        assert len(done) == 1 and done[0].resolution == out["filled"][0]["answer"] and done[0].choice == "A"
        assert out["defaulted"]
        dq = out["defaulted"][0]["field"]
        assert any(c.status == "resolved" and c.subject.startswith(f"clarify:{dq}:") and cc.DEFAULT_MARK in c.resolution
                   for c in rows)                                          # 到关口没答：按默认写法也落库
        assert any(c.status == "open" and c.kind == "范围确认" and c.subject.startswith("clarify:out_of_scope:")
                   for c in rows)                                          # 含糊：发确认卡
        assert any(d["ref"] == f"confirmation:{done[0].id}" for d in requirements.decisions(db, p))
        cc.answer(db, user, p, answers, [], list(cc.GATES))                       # 同样答案不重复落库
        assert len([c for c in _cards(db, p) if c.subject.startswith("clarify:")]) == len(
            [c for c in rows if c.subject.startswith("clarify:")])


# ---- 第 8 条：档位、保留期、经验积累单一真源（红线 5 相关） ----

def test_card_strict_project_standard_raises_card_and_refuses_data(lead):
    code = _new(lead)
    _sign_auths(lead, code)
    _save(lead, code, tier="严格档，资料不出客户现场")
    with SessionLocal() as db:
        p = _db_project(db, code)
        assert p.tier == "standard"                                         # 不自动改档
        cards = [c for c in _cards(db, p) if c.subject.startswith("tier:")]
        assert len(cards) == 1 and cards[0].kind == "范围确认" and cards[0].status == "open"
        assert "严格档" in cards[0].options["ABCDEF".index(cards[0].recommendation)]["text"]
        assert "严格档" in intake.data_refusal(db, p)                        # 确认前不收客户资料
        assert any("档位" in m for m in intake.gate1_missing(db, p))


def test_strict_project_never_relaxed_by_card(lead):
    code = _new(lead, tier="strict")
    _sign_auths(lead, code, ("annex3", "annex2"))
    _save(lead, code, tier="标准档")
    with SessionLocal() as db:
        p = _db_project(db, code)
        assert p.tier == "strict"                                           # 严格档不被放宽
        [card] = [c for c in _cards(db, p) if c.subject.startswith("tier:")]
        rec = card.options["ABCDEF".index(card.recommendation)]["text"]
        assert "维持严格档" in rec
        assert intake.data_refusal(db, p) == ""


def test_experience_reads_ledger_only(lead):
    code = _new(lead)
    card = _save(lead, code, experience="同意")
    assert card["fields"]["experience"]["value"] == "" and card["fields"]["experience"]["source"] == "授权台账"
    _sign_auths(lead, code, ("deid_consent",))
    st = lead.get(f"/api/projects/{code}/intake").json()
    assert "已签" in st["card"]["fields"]["experience"]["value"]


def test_retention_defaults_to_card_and_needs_reason_when_different(lead):
    code = _new(lead)
    _sign_auths(lead, code)
    _save(lead, code, retention="验收后保留 12 个月，到期销毁")
    with SessionLocal() as db:
        p = _db_project(db, code)
        p.retro_state = "skipped"
        db.commit()
    url = f"/api/projects/{code}/acceptance"
    today = date.today().isoformat()
    r = lead.post(url, json={"accepted_on": today, "retention_months": 6})
    assert r.status_code == 422 and "12" in r.json()["detail"]
    r = lead.post(url, json={"accepted_on": today})
    assert r.status_code == 200, r.text
    assert r.json()["retention_months"] == 12
    r = lead.post(url, json={"accepted_on": today, "retention_months": 6, "reason": "客户书面要求缩短"})
    assert r.status_code == 200 and r.json()["retention_months"] == 6


def test_retention_parse() -> None:
    from app.project import retention
    assert retention.card_months("保留 6 个月") == 6
    assert retention.card_months("验收后保留一年") == 12
    assert retention.card_months("半年") == 6
    assert retention.card_months("按告知模板默认保留期") is None


# ---- 第 11 条：补充协议与最新已核对卡比对 ----

def test_supplement_compared_with_latest_checked_card(lead, fake_store, agent):  # noqa: F811
    code = _new(lead)
    agent["out"] = {k: v for k, v in FULL.items() if k != "experience"}
    assert _upload(lead, code).status_code == 202
    _run_job()
    card = lead.get(f"/api/projects/{code}/intake").json()["card"]
    fields = {k: {"value": v["value"], "state": "verified" if v["value"] else "unstated"} for k, v in card["fields"].items()}
    assert lead.put(f"/api/projects/{code}/intake/card", json={"fields": fields, "checked": True}).status_code == 200
    agent["out"] = {"scope": "总部与两家分行安全运营中心", "confidentiality": "资料保密期 5 年"}
    assert _upload(lead, code, kind="supplement", text="补充协议（虚拟）\n范围扩大到两家分行。\n").status_code == 202
    _run_job()
    card = lead.get(f"/api/projects/{code}/intake").json()["card"]
    assert card["version"] == 2 and card["status"] == "draft"
    assert card["fields"]["scope"]["state"] == "clarify" and card["fields"]["confidentiality"]["state"] == "clarify"
    assert card["fields"]["goal"]["value"] == FULL["goal"] and card["fields"]["goal"]["state"] == "verified"
    with SessionLocal() as db:
        titles = [c.title for c in _cards(db, _db_project(db, code))]
    assert any("范围" in t and "第 1 版" in t for t in titles)
    assert any("保密条款" in t for t in titles)


# ---- 第 18 条：保密条款转定制项 ----

def test_confidentiality_becomes_customization_once(lead):
    code = _new(lead)
    _save(lead, code, confidentiality="交付件不出现客户全称；资料保密期 3 年")
    with SessionLocal() as db:
        p = _db_project(db, code)
        items = list(db.scalars(select(Customization).where(Customization.project_id == p.id)))
        assert sorted(i.text for i in items) == ["交付件不出现客户全称", "资料保密期 3 年"]
        assert {i.source for i in items} == {"card"}
        card = intake.latest(db, p)
        user = db.scalar(select(User).where(User.username == card.checked_by))
        intake.after_checked(db, user, p, card)                             # 重复触发不重复建
        assert len(list(db.scalars(select(Customization).where(Customization.project_id == p.id)))) == 2


# ---- 第 20 条：multifile 读已核对卡的 value ----

def test_multifile_context_reads_checked_card_values(lead):
    code = _new(lead)
    _save(lead, code, scope="总部安全运营中心与灾备机房")
    with SessionLocal() as db:
        p = _db_project(db, code)
        db.add(ContractCard(project_id=p.id, version=9, provisional=False, basis_kind="manual", status="draft",
                            fields={"scope": {"value": "草稿里的零信任改造", "state": ""}}, created_by="x"))
        db.commit()
        ctx = multifile.context(db, p)
    assert "灾备机房" in ctx.scope and "零信任" not in ctx.scope and "'value'" not in ctx.scope
