"""issue 1345（#1336 后续，示意 54 v4）：
① 驻场日报“发项目组”：推到其他项目成员的“我的任务”（站内，不外发），看过即收卡；审计只记日期与人数。
② 合同页（f-p-contract）：合同 / 应答书（建议书）/ 售前纪要逐项比对出“不一致，需要你定”，三选项逐项定；
   项目经理“核对完成并锁定”后范围基线锁定；“交客户在启动会上确认”的项进启动会“请您确认”A 类。
③ 资料回流：已入库但不属于资料清单的资料标“不入库”，可撤销，不走删除流程；审计不记原文。虚拟客户数据。"""
import secrets

import pytest
from sqlalchemy import select

from app.agents import call
from app.core.db import SessionLocal
from app.core.permissions import PROJECT_LEAD
from app.main import app
from app.models import AuditLog, Project
from app.project import intake
from app.services import gateway, storage

from .conftest import create_user, logged_in_client
from .test_form_import import fake_store  # noqa: F401  fixture
from .test_intake import _run_job, _upload

DAY = "2027-03-09"


def _project() -> str:
    code = f"BANK-A-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        db.add(Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard"))
        db.commit()
    return code


def _audits(code: str, action: str) -> list[AuditLog]:
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == action)))


def _daily_cards(c, code: str) -> list[dict]:
    r = c.get("/api/my-tasks")
    assert r.status_code == 200, r.text
    return [t for t in r.json()["tasks"] if t["kind"] == "daily_report" and t["project_code"] == code]


# ---------- ① 驻场日报发项目组 ----------

def test_daily_push_reaches_other_members_until_read():
    code = _project()
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    mate = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    outsider = logged_in_client(app, create_user(("consultant",)))
    assert outsider.post(f"/api/projects/{code}/onsite/daily/push", json={"day": DAY}).status_code == 404
    assert pm.post(f"/api/projects/{code}/onsite/daily/push", json={"day": "03-09"}).status_code == 422

    r = pm.post(f"/api/projects/{code}/onsite/daily/push", json={"day": DAY})
    assert r.status_code == 200, r.text
    assert r.json()["recipients"] == 1 and r.json()["date"] == DAY
    assert _daily_cards(pm, code) == []                                   # 发的人自己不收
    cards = _daily_cards(mate, code)
    assert len(cards) == 1 and "03-09" in cards[0]["title"] and f"day={DAY}" in cards[0]["link"]

    d = mate.get(f"/api/projects/{code}/onsite/daily", params={"day": DAY}).json()
    assert d["pushed"]["sent_by"] and d["pushed"]["recipients"] == 1
    assert _daily_cards(mate, code) == []                                 # 看过即收卡
    assert pm.get(f"/api/projects/{code}/onsite/daily", params={"day": "2027-03-10"}).json()["pushed"] is None

    pm.post(f"/api/projects/{code}/onsite/daily/push", json={"day": DAY})   # 再发一次重新提醒
    assert len(_daily_cards(mate, code)) == 1
    logs = _audits(code, "project.onsite_daily_push")
    assert len(logs) == 2 and all(x.result == "allowed" for x in logs)
    for c in (pm, mate, outsider):
        c.close()


# ---------- ② 合同页：不一致需要你定、核对完成并锁定 ----------

@pytest.fixture()
def lead():
    c = logged_in_client(app, create_user((PROJECT_LEAD,)))
    yield c
    c.close()


@pytest.fixture()
def agent(monkeypatch):
    box: dict = {"out": {}}

    def fake(db, code, message, **kw):
        return call.Result(gateway.Completion(text="{}", model="m", demo=False), box["out"], "v", "standard")
    monkeypatch.setattr(intake.call, "call", fake)
    return box


def _intake_project(lead) -> str:
    code = f"IN-{secrets.token_hex(3).upper()}"
    r = lead.post("/api/projects", json={"code": code, "tier": "standard", "product": "SOC", "industry": "银行/金融",
                                         "intake": True, "early_start": True})   # 合同未签先凭应答书、售前纪要启动
    assert r.status_code == 201, r.text
    return code


def _basis(lead, code, kind, out, agent) -> None:
    agent["out"] = out
    assert _upload(lead, code, kind=kind).status_code == 202
    _run_job()


@pytest.mark.usefixtures("fake_store")
def test_contract_inconsistencies_decide_then_lock(lead, agent):
    code = _intake_project(lead)
    base = {"goal": "建立安全运营体系", "scope": "安全运营现状评估、运营体系设计", "acceptance": "D4、D5 经甲方书面确认"}
    _basis(lead, code, "proposal", {**base, "period": "10 周", "exclusions": "提供 2 次制度宣贯培训"}, agent)
    _basis(lead, code, "presales", {**base, "period": "10 周"}, agent)
    _basis(lead, code, "contract", {**base, "period": "12 周"}, agent)
    ov = lead.get(f"/api/projects/{code}/intake").json()
    rows = {x["key"]: x for x in ov["inconsistencies"]}
    assert set(rows) == {"period", "exclusions"}                        # 合同有、别处没写的不算；合同没写、应答书写了算
    assert [s["basis_kind"] for s in rows["period"]["sources"]] == ["contract", "proposal", "presales"]
    assert rows["exclusions"]["sources"][0]["value"] == "" and rows["period"]["choice"] == ""
    assert set(ov["decision_choices"]) == {"contract", "include", "client"}

    if ov["card"]["status"] != "checked":                                # 先把要点卡核对完
        assert lead.put(f"/api/projects/{code}/intake/card",
                        json={"fields": ov["card"]["fields"], "checked": True}).status_code == 200
    r = lead.post(f"/api/projects/{code}/intake/lock")
    assert r.status_code == 409 and "不一致" in r.json()["detail"]

    mate = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    assert mate.put(f"/api/projects/{code}/intake/decisions", json={"key": "period", "choice": "contract"}
                    ).status_code == 403
    assert mate.post(f"/api/projects/{code}/intake/lock").status_code == 403
    mate.close()
    assert lead.put(f"/api/projects/{code}/intake/decisions", json={"key": "period", "choice": "bogus"}
                    ).status_code == 422
    assert lead.put(f"/api/projects/{code}/intake/decisions", json={"key": "goal", "choice": "contract"}
                    ).status_code == 422                                  # 没有不一致的要点不能定
    lead.put(f"/api/projects/{code}/intake/decisions", json={"key": "period", "choice": "contract"})
    ov = lead.put(f"/api/projects/{code}/intake/decisions", json={"key": "exclusions", "choice": "client"}).json()
    assert {x["key"]: x["choice"] for x in ov["inconsistencies"]} == {"period": "contract", "exclusions": "client"}
    assert any(x["item"] == "不包含项" and "启动会" in x["suggestion"] for x in ov["kickoff_confirm"])

    ov = lead.post(f"/api/projects/{code}/intake/lock").json()
    assert ov["card"]["locked_by"] and ov["card"]["locked_at"]
    assert lead.post(f"/api/projects/{code}/intake/lock").status_code == 409
    assert lead.put(f"/api/projects/{code}/intake/decisions", json={"key": "period", "choice": "include"}
                    ).status_code == 409                                  # 锁定后不再改，改动进变更
    log = [x for x in _audits(code, "project.contract_card.lock") if x.result == "allowed"]
    assert len(log) == 1 and "12 周" not in str(log[0].detail or "")


# ---------- ③ 资料回流：不入库 ----------

@pytest.fixture()
def s3(monkeypatch):
    box: dict = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda _area, key, data, _ct="": box.setdefault(key, data))
    monkeypatch.setattr(storage, "delete", lambda _area, key: box.pop(key, None))
    return box


@pytest.mark.usefixtures("s3")
def test_exclude_unlinked_material_and_undo():
    code = _project()
    c = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    r = c.post(f"/api/projects/{code}/materials/intake",
               files=[("files", ("会议签到表.txt", "启动会签到（虚拟）".encode(), "text/plain"))])
    assert r.status_code == 200, r.text
    assert r.json()["ledger"]["unlinked"] == ["D-01"]

    r = c.post(f"/api/projects/{code}/materials/unlinked/D-01/exclude")
    assert r.status_code == 200, r.text
    assert r.json()["unlinked"] == [] and r.json()["excluded"] == ["D-01"]
    assert c.get(f"/api/projects/{code}/evidences/D-01").status_code == 200       # 不走删除，资料还在
    assert c.post(f"/api/projects/{code}/materials/unlinked/D-01/exclude").status_code == 409
    assert c.post(f"/api/projects/{code}/materials/unlinked/D-09/exclude").status_code == 404

    r = c.delete(f"/api/projects/{code}/materials/unlinked/D-01/exclude")
    assert r.status_code == 200 and r.json()["unlinked"] == ["D-01"] and r.json()["excluded"] == []
    assert c.delete(f"/api/projects/{code}/materials/unlinked/D-01/exclude").status_code == 409
    logs = _audits(code, "project.material_exclude")
    assert len(logs) == 2 and "签到" not in str([x.detail for x in logs])
    outsider = logged_in_client(app, create_user(("consultant",)))
    assert outsider.post(f"/api/projects/{code}/materials/unlinked/D-01/exclude").status_code == 404
    outsider.close()
    c.close()
