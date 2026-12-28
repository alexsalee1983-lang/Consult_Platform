"""六期 A104：授权关口移到“收第一份客户资料之前”、不卡开工；签字页经 Agent 核验后关口变绿；承诺签回日期与提醒卡；授权台账只读。"""
import secrets
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.agents import call
from app.core.db import SessionLocal
from app.core.permissions import PROJECT_LEAD
from app.main import app
from app.models import AuditLog, Project
from app.project import intake
from app.project import my_tasks as mt
from app.services import gateway

from .conftest import create_user, logged_in_client

PAGE = "客户数据授权与告知书（签字页）\n项目：{code}\n档位：标准档\n甲方签字：（已签）\n日期：{day}\n"


@pytest.fixture()
def lead():
    c = logged_in_client(app, create_user((PROJECT_LEAD,)))
    yield c
    c.close()


@pytest.fixture()
def verifier(monkeypatch):
    box: dict = {"out": None, "calls": 0}

    def fake(db, code, message, **kw):
        box["calls"] += 1
        assert code == intake.AGENT and "签字页正文" in message
        return call.Result(gateway.Completion(text="{}", model="m", demo=False), box["out"], "v", "standard")
    monkeypatch.setattr(intake.call, "call", fake)
    return box


def _new(c, tier="standard") -> str:
    code = f"AG-{secrets.token_hex(3).upper()}"
    r = c.post("/api/projects", json={"code": code, "tier": tier, "product": "SOC", "industry": "银行/金融",
                                      "intake": True})
    assert r.status_code == 201, r.text
    return code


def _page(c, code, text=None):
    text = text or PAGE.format(code=code, day=clock.today().isoformat())
    return c.post(f"/api/projects/{code}/intake/signature",
                  files={"file": ("签字页.txt", text.encode(), "text/plain")})


def _ok(code: str, **kw) -> dict:
    return {"signed": True, "signed_on": clock.today().isoformat(), "tier": "标准保护", "project_match": True, **kw}


def test_start_not_blocked_but_client_data_refused(lead):
    code = _new(lead)
    st = lead.get(f"/api/projects/{code}/intake").json()
    assert st["gate1"]["missing"] == ["合同要点卡未核对"]                     # 授权不再卡开工
    assert st["data_refusal"].startswith("授权书未签回")
    note = {"kind": "interview", "title": "访谈", "content": "SOC 值班情况", "interviewee_role": "运维主管"}
    r = lead.post(f"/api/projects/{code}/notes", json=note)                     # 访谈纪要录入
    assert r.status_code == 422 and r.json()["detail"].startswith("授权书未签回")
    r = lead.post(f"/api/projects/{code}/documents",                             # 客户资料导入
                  files={"file": ("制度.txt", "值班制度（虚拟）".encode(), "text/plain")})
    assert r.status_code == 422 and r.json()["detail"].startswith("授权书未签回")
    with SessionLocal() as db:                                                  # 自评回收（服务层同一关口）
        p = db.scalar(select(Project).where(Project.code == code))
        from app.project import selfeval, survey
        with pytest.raises(survey.SurveyError) as e:
            selfeval.import_answers(db, db.scalar(select(intake.User).limit(1)), p, None, 1, "", [], [])  # type: ignore[arg-type]
        assert e.value.status == 422 and str(e.value.detail).startswith("授权书未签回")


def test_legacy_tier_name_on_signed_page_still_accepted(lead, verifier):
    """A194：术语表改名前印好的签字页写“标准档”，核验照认（不因改名把已签回的页判不一致）。"""
    code = _new(lead)
    verifier["out"] = _ok(code, tier="标准档")
    assert _page(lead, code).json()["passed"] is True


def test_signature_page_verified_turns_gate_green(lead, verifier):
    code = _new(lead)
    verifier["out"] = _ok(code)
    r = _page(lead, code)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["passed"] is True and body["reasons"] == []
    assert body["ledger"]["signed"] is True and body["ledger"]["data_refusal"] == ""
    kinds = {x["kind"]: (x["current"] or {}).get("status") for x in body["ledger"]["ledger"]}
    assert kinds["annex3"] == "signed" and kinds["annex1"] == "signed"
    note = {"kind": "interview", "title": "访谈", "content": "SOC 值班情况", "interviewee_role": "运维主管"}
    assert lead.post(f"/api/projects/{code}/notes", json=note).status_code == 201
    with SessionLocal() as db:
        logs = list(db.scalars(select(AuditLog).where(AuditLog.project_code == code)))
    assert any(a.action == "project.authorization.verify" and a.result == "allowed" for a in logs)
    details = " ".join(a.detail or "" for a in logs)
    assert "甲方签字" not in details and "签字页正文" not in details              # 审计不记原文


@pytest.mark.parametrize("out,reason", [
    ({"signed": False}, "未见客户签字或盖章"),
    ({"signed_on": ""}, "签署日期"),
    ({"signed_on": (clock.today() + timedelta(days=3)).isoformat()}, "签署日期"),
    ({"tier": "严格档"}, "档位"),
    ({"project_match": False}, "项目"),
])
def test_signature_page_rejected_with_reason(lead, verifier, out, reason):
    code = _new(lead)
    verifier["out"] = {**_ok(code), **out}
    r = _page(lead, code)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["passed"] is False and any(reason in x for x in body["reasons"])
    assert body["ledger"]["signed"] is False and body["ledger"]["data_refusal"].startswith("授权书未签回")


def test_signature_page_demo_or_unparsed_not_passed(lead, verifier):
    code = _new(lead)
    verifier["out"] = None                                                      # 演示模式没有结构化输出
    body = _page(lead, code).json()
    assert body["passed"] is False and body["reasons"]


def test_signature_page_only_manager_and_strict_manual(lead, verifier):
    code = _new(lead)
    other = logged_in_client(app, create_user((PROJECT_LEAD,)))
    try:
        assert _page(other, code).status_code == 404                           # 非成员 404
        assert other.get(f"/api/projects/{code}/intake/authorizations").status_code == 404
        assert other.put(f"/api/projects/{code}/intake/promise", json={"due": clock.today().isoformat()}).status_code == 404
    finally:
        other.close()
    strict = _new(lead, tier="strict")
    r = _page(lead, strict)
    assert r.status_code == 422 and verifier["calls"] == 0                      # 严格档签字页不上传，手工登记


def test_promise_date_and_reminder_card(lead):
    code = _new(lead)
    due = clock.today() + timedelta(days=1)
    r = lead.put(f"/api/projects/{code}/intake/promise", json={"due": due.isoformat()})
    assert r.status_code == 200, r.text
    led = lead.get(f"/api/projects/{code}/intake/authorizations").json()
    assert led["promise"]["due"] == due.isoformat() and led["promise"]["overdue"] is False
    assert all(x["kind"] != "sign_promise" for x in led["ledger"])              # 承诺日期不算授权种类
    tasks = lead.get("/api/my-tasks").json()
    mine = [t for t in tasks["tasks"] if t["kind"] == "auth_signback" and t["project_code"] == code]
    assert len(mine) == 1 and due.isoformat() in mine[0]["title"]
    assert mine[0]["link"] == f"/project/{code}/p0-facts?view=contract"   # #1092：直达合同包（issue 2013 并入项目全景），不经场前回收页
    # 过期：升为今天必须
    lead.put(f"/api/projects/{code}/intake/promise", json={"due": (clock.today() - timedelta(days=1)).isoformat()})
    assert lead.get(f"/api/projects/{code}/intake/authorizations").json()["promise"]["overdue"] is True
    # 签回后提醒卡收起
    for k in ("annex3", "annex1"):
        lead.post(f"/api/projects/{code}/intake/authorizations",
                  json={"kind": k, "status": "signed", "version": "v1", "signed_on": clock.today().isoformat()})
    tasks = lead.get("/api/my-tasks").json()
    assert not [t for t in tasks["tasks"] if t["kind"] == "auth_signback" and t["project_code"] == code]
    # 承诺日期不能通过登记授权接口写入
    r = lead.post(f"/api/projects/{code}/intake/authorizations",
                  json={"kind": "sign_promise", "status": "signed", "signed_on": clock.today().isoformat()})
    assert r.status_code == 422


def test_ledger_read_only_for_members(lead):
    code = _new(lead)
    r = lead.get(f"/api/projects/{code}/intake/authorizations")
    assert r.status_code == 200
    body = r.json()
    assert body["signed"] is False and body["required"] and body["promise"] is None
    assert mt.KINDS["auth_signback"]
