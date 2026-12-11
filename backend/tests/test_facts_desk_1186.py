"""六期 #1186：事实清单工作台补齐 54-v4——改事实回写重算、被报告引用、选项。

- 每条事实带本题选项（改事实时下拉选）和“被报告引用”的章（控制项在差距分析发现表里的：2 发现表、5 分域分析）。
- 改事实（POST survey/facts/{id}/revise）：新记一条 channel=revise 的答案并确认（旧答案标已替代、留痕），
  被报告引用的控制项把差距分析报告相关章标“需更新”，同题改了已定事实的照旧标 D3 需更新；
  没改动、选项不存在、角色写了姓名样式、客户已确认的事实（要改须客户再确认）一律拒绝；审计不记原文；非成员 404。
"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Finding, Project
from app.models.survey import SurveyAnswer
from app.project import d3_confirm, loops

from .test_survey import Q1, Q2, _answers, _bank, _client, _project  # noqa: F401  (_bank 是 autouse 夹具)
from .conftest import create_user, logged_in_client, survey_pack


def _returned(code: str, c) -> None:
    pack = survey_pack(code)
    r = c.post(f"/api/projects/{code}/survey/packs/{pack['code']}/results",
               json={"pack_hash": pack["pack_hash"], "responses": [_answers("SOC 主管")]})
    assert r.status_code == 201, r.text


def _facts(c, code: str) -> dict[str, dict]:
    r = c.get(f"/api/projects/{code}/survey/facts")
    assert r.status_code == 200, r.text
    return {f["qid"]: f for f in r.json() if f["fact_status"] != "superseded"}


def _cite(code: str, qid: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        control = db.scalar(select(SurveyAnswer.control).where(SurveyAnswer.project_id == p.id, SurveyAnswer.qid == qid))
        db.add(Finding(project_id=p.id, fid="F-01", control_code=control, domain="流程", item="告警分级",
                       current="有分级表", conclusion="部分符合"))
        db.commit()


def test_facts_carry_options_and_report_refs():
    code = _project("standard")
    c = _client(code)
    _returned(code, c)
    _cite(code, Q1)
    facts = _facts(c, code)
    assert [o["key"] for o in facts[Q1]["options"]][:3] == ["A", "B", "C"]
    assert facts[Q1]["options"][2]["label"] == facts[Q1]["label"]
    assert facts[Q1]["report"] == ["2 发现表", "5 分域分析"]
    assert facts[Q2]["report"] == []


def test_revise_writes_back_and_marks_report(monkeypatch):
    code = _project("standard")
    c = _client(code)
    _returned(code, c)
    _cite(code, Q1)
    calls: list[list] = []
    real = loops.on_upstream_change
    monkeypatch.setattr(loops, "on_upstream_change", lambda db, p, reason, targets: calls.append(targets) or real(db, p, reason, targets))
    old = _facts(c, code)[Q1]
    url = f"/api/projects/{code}/survey/facts/{old['id']}/revise"
    assert c.post(url, json={"value": old["value"], "confirmed_role": "SOC 主管"}).status_code == 422     # 没改动
    assert c.post(url, json={"value": "Z", "confirmed_role": "SOC 主管"}).status_code == 422              # 选项不存在
    assert c.post(url, json={"value": "A", "confirmed_role": ""}).status_code == 422                       # 要写确认人角色
    r = c.post(url, json={"value": "A", "confirmed_role": "SOC 主管"})
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["id"] != old["id"] and new["channel"] == "revise" and new["fact_status"] == "confirmed"
    assert new["value"] == "A" and new["report"] == ["2 发现表", "5 分域分析"]
    assert [("D4", 2), ("D4", 5)] in calls
    facts = _facts(c, code)
    assert facts[Q1]["id"] == new["id"]
    with SessionLocal() as db:
        assert db.get(SurveyAnswer, old["id"]).fact_status == "superseded"      # 旧答案留痕
        log = db.scalars(select(AuditLog).where(AuditLog.action == "survey.revise", AuditLog.project_code == code)).all()
        assert len(log) == 1 and "告警" not in str(log[0].detail)
    # 没被报告引用的事实：不标报告
    calls.clear()
    q2 = facts[Q2]
    r = c.post(f"/api/projects/{code}/survey/facts/{q2['id']}/revise", json={"value": "A", "confirmed_role": "SOC 主管"})
    assert r.status_code == 200 and r.json()["report"] == []
    assert not any(t for t in calls if ("D4", 2) in t)


def test_revise_client_confirmed_is_read_only(monkeypatch):
    code = _project("standard")
    c = _client(code)
    _returned(code, c)
    f = _facts(c, code)[Q1]
    monkeypatch.setattr(d3_confirm, "client_confirmed", lambda db, p: {Q1})
    r = c.post(f"/api/projects/{code}/survey/facts/{f['id']}/revise", json={"value": "A", "confirmed_role": "SOC 主管"})
    assert r.status_code == 409 and "客户" in r.json()["detail"]


def test_revise_non_member_404():
    code = _project("standard")
    c = _client(code)
    _returned(code, c)
    f = _facts(c, code)[Q1]
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.post(f"/api/projects/{code}/survey/facts/{f['id']}/revise",
                      json={"value": "A", "confirmed_role": "SOC 主管"}).status_code == 404
