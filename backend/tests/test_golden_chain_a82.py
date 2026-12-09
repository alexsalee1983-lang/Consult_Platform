"""五期 A82：交付链黄金项目端到端回归（CI 质量门；决策记录 2026-12-03 第④条）。

虚拟客户 BANK-A，一条用例链走完：合同上传 → 模拟模型抽要点卡 → 项目经理核对 → 授权台账 → A40 规则检查与澄清
→ D1 表单预填 → D1 成稿（只填卡里没有的项）→ 客户要求转定制项 → D1 签署（查关口 1）→ D2 程序生成（范围、
资料、访谈取已签 D1）→ Agent 项目卡 → 输出包组件 → 结项验收标准逐条。
每段断言上游字段原样到了下游（断言清单对照 cp-out/audit/交付链数据流审计_20261203.md 第三节）。模型只打桩，不联网。
交付链工作项改动后本文件必须保持绿；红了先查是哪一段断了，不要改断言迁就代码。
"""
import secrets

import pytest
from sqlalchemy import select

from app.agents import call, runtime
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.permissions import PROJECT_LEAD
from app.main import app
from app.models import Confirmation, Customization, Job, Project, User
from app.project import closeout, contract_checks, customizations, d2pack, intake, outputs, quality, survey
from app.services import gateway

from .conftest import create_user, logged_in_client
from .test_d2pack import _sign_d1
from .test_deliverables import _base
from .test_form_import import fake_store  # noqa: F401  fixture
from .test_intake import _run_job, _sign_auths, _upload

TAG = "".join(secrets.choice("ABCDEFGHJKLMNP") for _ in range(4))
Q_IN, Q_OUT = f"SOC-G{TAG}-001", f"SOC-G{TAG}-002"
OPTS = [{"key": "A", "text": "没有"}, {"key": "B", "text": "有并执行"}]
BANK = [
    {"id": Q_IN, "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.01"], "kind": "closed",
     "stem": f"是否有书面的告警分级规则 {TAG}", "options": OPTS, "respondent_roles": ["运营值班"], "channel": "self"},
    {"id": Q_OUT, "product": "SOC", "domain": "组织与人员", "control_ids": ["SOC.ORG.01"], "kind": "closed",
     "stem": f"安全运营岗位是否有书面职责 {TAG}", "options": OPTS, "respondent_roles": ["运营值班"],
     "channel": "self"},
]
CONTRACT = "服务合同（虚拟）\n甲方：BANK-A\n服务内容：安全运营现状评估、运营体系设计。\n"
# 模拟模型从合同抽出的要点（BANK-A 虚拟客户）
EXTRACTED = {
    "goal": "为 BANK-A 建立安全运营体系，形成 12 个月整改路线图",
    "scope": ["流程（告警分级与交接班）", "运营体系设计"],
    "exclusions": ["组织与人员 不在本次评估", "等保测评"],
    "deliverables": "D1～D8；D5 另加外包管理方案",
    "acceptance": "每份交付件提交后 5 个工作日内书面确认；终验以 D8 签收为准",
    "period": "2027-01-05 至 2027-03-31",
    "milestones": "启动、调研、分析、设计、验收",
    "payments": "首付 30%；D4 签收后 40%；终验后 30%",
    "tier": "标准档",
    "retention": "按告知模板默认保留期",
    "experience": "同意",
    "requirements": "D5 增加“外包管理方案”",
    "confidentiality": "交付件不得出现客户系统名称",
    "roles": "客户方：信息科技部安全负责人\n客户方：运营值班长",
}
CLARIFY = "milestones"                       # 唯一一项“待与客户澄清”：走 A40 澄清 → 答案落库
MATERIAL = f"BANK-A 夜班交接记录样表 {TAG}"
INTERVIEW = f"运营值班长 {TAG}｜第 2 周周三上午"


@pytest.fixture(scope="module", autouse=True)
def _bank():
    with SessionLocal() as db:
        survey.import_bank(db, BANK)


@pytest.fixture()
def golden(monkeypatch, fake_store):  # noqa: F811
    monkeypatch.setattr(get_settings(), "auto_flow", True)
    monkeypatch.setattr(get_settings(), "survey_spot_rate", 0.0)
    real = survey.select_questions
    monkeypatch.setattr(survey, "select_questions",
                        lambda db, p: [q for q in real(db, p) if q.qid in (Q_IN, Q_OUT)])

    def fake_model(db, code, message, **kw):
        assert code == "consult-coordinator" and "BANK-A" in message
        return call.Result(gateway.Completion(text="{}", model="m", demo=False), dict(EXTRACTED), "v", "standard")
    monkeypatch.setattr(intake.call, "call", fake_model)

    lead = logged_in_client(app, create_user((PROJECT_LEAD,)))
    code = f"BANK-A{secrets.token_hex(2).upper()}"   # 代号第二段最多 6 位
    r = lead.post("/api/projects", json={"code": code, "tier": "standard", "product": "SOC", "industry": "银行/金融",
                                         "intake": True, "early_start": False})
    assert r.status_code == 201, r.text
    writer = create_user(("consultant",), {code: "manager"})
    signer = create_user(("consultant",), {code: "manager"})          # 写签分离：另一位项目经理签
    pm = logged_in_client(app, writer)
    yield code, lead, pm, writer[0], signer[0]
    pm.close()
    lead.close()
    with SessionLocal() as db:                       # 本用例排队的任务不留给后面的测试
        for j in db.scalars(select(Job).where(Job.project_code == code, Job.status == "queued")):
            db.delete(j)
        db.commit()


def _project(db, code: str) -> Project:
    return db.scalar(select(Project).where(Project.code == code))


def _user(db, name: str) -> User:
    return db.scalar(select(User).where(User.username == name))


def _lines(v: str | list[str]) -> str:
    return "\n".join(v) if isinstance(v, list) else v


def test_golden_bank_a_contract_to_outputs(golden):
    code, lead, pm, writer, signer = golden

    # ---- 段 1：合同上传 → 模拟模型抽要点卡（草稿，字段带来源，正文不留存） ----
    assert _upload(lead, code, text=CONTRACT).status_code == 202
    _run_job()
    card = lead.get(f"/api/projects/{code}/intake").json()["card"]
    assert card["status"] == "draft"
    for k, v in EXTRACTED.items():
        if k == "experience":                    # 经验积累只认授权台账，不从合同抽（A78 单一真源）
            continue
        assert card["fields"][k]["value"] == _lines(v), k
        assert card["fields"][k]["source"] == "合同", k

    # ---- 段 2：项目经理逐项核对（值不改，只标状态）+ 授权台账 → 关口 1 进入条件齐 ----
    fields = {k: {"value": f["value"],                 # 合同没写的（如 C10 报价字段）标“合同未写明”
                  "state": "clarify" if k == CLARIFY else "verified" if f["value"] else "unstated"}
              for k, f in card["fields"].items()}
    r = lead.put(f"/api/projects/{code}/intake/card", json={"fields": fields, "checked": True})
    assert r.status_code == 200, r.text
    st = _sign_auths(lead, code, ("annex3", "annex1", "deid_consent"))
    assert st["gate1"]["missing"] == [] and st["data_refusal"] == ""
    with SessionLocal() as db:
        p = _project(db, code)
        assert p.tier == "standard" and intake.tier_conflict(db, p) is None          # 卡档位与立项一致（审计 8）
        conf = [i.text for i in db.scalars(select(Customization).where(Customization.project_id == p.id))]
        assert any(EXTRACTED["confidentiality"] in t for t in conf), conf             # 保密条款转定制项（审计 18）

    # ---- 段 3：A40 规则检查读库内卡：只问待澄清那一项；答案落库成决定记录 ----
    with SessionLocal() as db:
        p = _project(db, code)
        ev = contract_checks.evaluate(db, p)
        assert not ev["blocked"] and ev["todo"] == []
        asked = {q["field"] for q in ev["questions"]}
        assert asked and "in_scope" not in asked and "out_of_scope" not in asked and "kb_consent" not in asked, asked
        me = _user(db, intake.latest(db, p).checked_by)
        answers = [{"question": q["id"], "option": 1} for q in ev["questions"]]
        out = contract_checks.answer(db, me, p, answers, [], list(contract_checks.GATES))
        db.commit()
        filled = {f["question"]: f["answer"] for f in out["filled"]}
        assert filled and not out["confirm"]
        done = [c for c in db.scalars(select(Confirmation).where(Confirmation.project_id == p.id))
                if c.status == "resolved" and c.subject.startswith("clarify:")]
        assert {c.resolution for c in done} >= set(filled.values())

    # ---- 段 4：D1 表单预填：已核对的要点原样带入，有卡不给“按合同生成” ----
    r = pm.get(f"{_base(code, 'D1')}/form")
    assert r.status_code == 200, r.text
    form = r.json()
    assert form["card"] == {"version": 1, "provisional": False}
    pre = {f["key"]: f["default"] for s in form["sections"] for f in s["fields"]}
    assert pre["goal"] == EXTRACTED["goal"]
    assert pre["in_scope"] == _lines(EXTRACTED["scope"])
    assert pre["out_of_scope"] == _lines(EXTRACTED["exclusions"])
    assert pre["period"] == EXTRACTED["period"]
    assert pre["client_requirements"] == EXTRACTED["requirements"]
    assert "客户方｜信息科技部安全负责人｜" in pre["roles"].splitlines()

    # ---- 段 5：D1 成稿（只补卡里没有的：资料初单、访谈对象）→ 客户要求转结构类定制项 → 项目经理确认 ----
    values = {k: v for k, v in pre.items() if v}
    values.update(client_materials=MATERIAL, interviewees=INTERVIEW)
    r = pm.post(f"{_base(code, 'D1')}/form", json={"values": values})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        p = _project(db, code)
        items = list(db.scalars(select(Customization).where(Customization.project_id == p.id,
                                                            Customization.source == "d1")))
        assert [(i.kind, i.action, i.deliverable_code, i.status) for i in items] == \
            [("structure", "add", "D5", "pending_pm")]
        open_ids = list(db.scalars(select(Confirmation.id).where(
            Confirmation.project_id == p.id, Confirmation.kind == customizations.PM_KIND,
            Confirmation.status == "open")))
    assert open_ids
    for cid in open_ids:
        assert pm.post(f"/api/confirmations/{cid}/resolve", json={"choice": "A"}).status_code == 200

    # ---- 段 6：D1 签署（关口 1 已齐才放行）→ D2 自动生成：范围、资料、访谈全取已签 D1 ----
    with SessionLocal() as db:
        p = _project(db, code)
        d1 = next(d for d in p.deliverables if d.code == "D1")
        assert quality._gate1_block(db, p, d1) == ""
    _sign_d1(code, signer)
    with SessionLocal() as db:
        p = _project(db, code)
        assert next(d for d in p.deliverables if d.code == "D1").status == "signed"
        inside, outside, source = d2pack.scope(db, p)
        assert source == "D1 启动包"
        assert all(x in inside for x in EXTRACTED["scope"]) and all(x in outside for x in EXTRACTED["exclusions"])
        d2 = next(d for d in p.deliverables if d.code == "D2")
        bodies = [s.versions[-1].body for s in d2.sections]
    assert len(bodies) == len(d2pack.TITLES)
    mats, plan, interview = bodies
    assert BANK[0]["stem"] in plan                                   # 范围内的“流程”域题目进调研包
    assert BANK[1]["stem"] not in "\n".join(bodies)                  # 不包含项点名的“组织与人员”域不进
    assert MATERIAL in mats and f"运营值班长 {TAG}" in interview

    # ---- 段 7：Agent 项目卡带合同范围与干系人（交付侧 Agent 起草与评审都能核对范围） ----
    with SessionLocal() as db:
        pcard = runtime.project_card(db, _user(db, writer), "solution-designer", code)
    assert "平台暂未录入" not in pcard
    assert "运营体系设计" in pcard and "等保测评" in pcard and "信息科技部安全负责人" in pcard

    # ---- 段 8：输出包组件随已确认的结构类定制项增加 ----
    with SessionLocal() as db:
        data = outputs.packs(_project(db, code))
    comps = {x["id"]: x for s in data["stages"] for d in s["deliverables"] for x in d["components"]}
    assert comps["D5-C07"]["included"] is True and comps["D5-C07"]["customization"].startswith("C-")
    assert comps["D1-C01"]["included"] is True

    # ---- 段 9：结项按要点卡验收标准逐条列出待勾选 ----
    with SessionLocal() as db:
        items = closeout.acceptance_items(db, _project(db, code))
    assert [i["text"] for i in items] == EXTRACTED["acceptance"].split("；")
    assert not any(i["checked"] for i in items)
