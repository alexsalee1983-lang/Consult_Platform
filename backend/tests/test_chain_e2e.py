"""五期 A81：交付链跨步端到端回归（虚拟客户 BANK-A，模型不调用）。

立项要点卡（直接造已核对卡）→ D1 表单 → D1 签署 → D2 程序生成 → 输出包组件。
每一步只断言“上游的数据到了下游”；尚未接通、等 A77（feat/p5-card-flow）的断言用 xfail(strict=True) 标出，
A77 合并后这些用例会意外通过而报错，届时去掉标记转正。
"""
import secrets

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import Confirmation, ContractCard, Customization, Deliverable, Job, Project
from app.project import customizations, d2pack, outputs, survey
from app.seed import DELIVERABLES

from .conftest import create_user, logged_in_client
from .test_d2pack import _sign_d1
from .test_deliverables import _base
from .test_forms import D1_VALUES

TAG = "".join(secrets.choice("ABCDEFGHJKLMNP") for _ in range(4))
QS = [f"SOC-E{TAG}-00{i}" for i in (1, 2)]
OPTS = [{"key": "A", "text": "没有"}, {"key": "B", "text": "有并执行"}]
BANK = [
    {"id": QS[0], "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.01"], "kind": "closed",
     "stem": f"是否有书面的告警分级规则 {TAG}", "options": OPTS, "respondent_roles": ["运营值班"], "channel": "self"},
    {"id": QS[1], "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.03"], "kind": "closed",
     "stem": f"交接班怎么交接未处理完的告警 {TAG}", "options": OPTS, "respondent_roles": ["运营值班"],
     "channel": "onsite"},
]
# 要点卡（BANK-A 虚拟客户），项目经理已逐项核对
CARD = {
    "goal": {"value": "为 BANK-A 建立 SOC 运营体系，覆盖监测、响应与值班", "state": "verified"},
    "scope": {"value": "现状评估\n运营体系设计", "state": "verified"},
    "exclusions": {"value": "等保测评", "state": "verified"},
    "deliverables": {"value": "D1～D8；另加外包管理方案", "state": "verified"},
    "period": {"value": "12 周", "state": "verified"},
    "requirements": {"value": "D5 增加“外包管理方案”", "state": "verified"},
}
MATERIAL = f"BANK-A 夜班交接记录样表 {TAG}"


@pytest.fixture(scope="module", autouse=True)
def _bank():
    with SessionLocal() as db:
        survey.import_bank(db, BANK)


@pytest.fixture()
def chain(monkeypatch):
    monkeypatch.setattr(get_settings(), "auto_flow", True)
    monkeypatch.setattr(get_settings(), "survey_spot_rate", 0.0)
    real = survey.select_questions
    monkeypatch.setattr(survey, "select_questions", lambda db, p: [q for q in real(db, p) if q.qid in QS])
    code = f"E2E-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard", total_weeks=12)
        p.deliverables = [Deliverable(code=f"D{i + 1}", title=t) for i, t in enumerate(DELIVERABLES)]
        db.add(p)
        db.flush()
        db.add(ContractCard(project_id=p.id, version=1, basis_kind="manual", status="checked", fields=CARD,
                            created_by="t"))
        db.commit()
    user = create_user(("consultant",), {code: "manager"})
    c = logged_in_client(app, user)
    signer = create_user(("consultant",), {code: "manager"})          # 写签分离：另一位项目经理签
    yield code, c, signer[0]
    c.__exit__(None, None, None)
    with SessionLocal() as db:                       # 本文件排队的评审任务不留给后面的测试
        for j in db.scalars(select(Job).where(Job.project_code == code, Job.status == "queued")):
            db.delete(j)
        db.commit()


def _form_defaults(c, code: str) -> dict[str, str]:
    r = c.get(f"{_base(code, 'D1')}/form")
    assert r.status_code == 200, r.text
    return {f["key"]: f["default"] for s in r.json()["sections"] for f in s["fields"]}


def _submit_d1(c, code: str) -> None:
    values = {**D1_VALUES, "client_materials": MATERIAL, "client_requirements": CARD["requirements"]["value"],
              "interviewees": "安全运营主管｜第 2 周周三上午"}
    r = c.post(f"{_base(code, 'D1')}/form", json={"values": values})
    assert r.status_code == 201, r.text


def _approve_structural(c, code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        ids = list(db.scalars(select(Confirmation.id).where(Confirmation.project_id == p.id,
                                                             Confirmation.kind == customizations.PM_KIND,
                                                             Confirmation.status == "open")))
    for cid in ids:
        assert c.post(f"/api/confirmations/{cid}/resolve", json={"choice": "A"}).status_code == 200


def _d2_bodies(code: str) -> list[str]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d2 = next(d for d in p.deliverables if d.code == "D2")
        return [s.versions[-1].body for s in d2.sections]


def _components(code: str) -> dict[str, dict]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        data = outputs.packs(p)
    return {x["id"]: x for st in data["stages"] for d in st["deliverables"] for x in d["components"]}


def test_chain_card_d1_sign_d2_outputs(chain):
    """主干：要点卡已核对 → D1 表单成稿 → 客户要求转定制项 → D1 签署 → D2 三件 → 输出包按定制项增组件。"""
    code, c, signer = chain
    _submit_d1(c, code)
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        items = list(db.scalars(select(Customization).where(Customization.project_id == p.id)))
        assert [(i.source, i.kind, i.action, i.deliverable_code, i.status) for i in items] == \
            [("d1", "structure", "add", "D5", "pending_pm")]
        assert p.total_weeks == 12
    _approve_structural(c, code)
    _sign_d1(code, signer)
    bodies = _d2_bodies(code)
    assert len(bodies) == len(d2pack.TITLES)                              # D1 签署即生成 D2 三件
    assert f"是否有书面的告警分级规则 {TAG}" in bodies[1]
    comps = _components(code)
    assert comps["D5-C07"]["included"] is True and comps["D5-C07"]["customization"].startswith("C-")
    assert comps["D1-C01"]["included"] is True


@pytest.mark.xfail(strict=True, reason="等 A77")
def test_d1_form_prefilled_from_checked_card(chain):
    """要点卡 → D1 表单初值（审计第 1 条，A77 intake.prefill_card）。"""
    code, c, _ = chain
    pre = _form_defaults(c, code)
    assert "BANK-A" in pre["goal"] and "现状评估" in pre["in_scope"] and "等保测评" in pre["out_of_scope"]


@pytest.mark.xfail(strict=True, reason="等 A77")
def test_d1_requirements_prefilled_from_card(chain):
    """要点卡客户书面要求 → D1 客户要求栏（审计第 12 条第一段，A77 预填）。"""
    code, c, _ = chain
    assert _form_defaults(c, code)["client_requirements"] == CARD["requirements"]["value"]


@pytest.mark.xfail(strict=True, reason="等 A77")
def test_d2_materials_and_interviewees_follow_signed_d1(chain):
    """已签 D1 的资料初单、访谈对象 → D2 资料清单、现场访谈（审计第 7 条，d2pack 与 A77 同文件，A77 合并后另开）。"""
    code, c, signer = chain
    _submit_d1(c, code)
    _sign_d1(code, signer)
    mats, _, interview = _d2_bodies(code)
    assert MATERIAL in mats and "安全运营主管" in interview
