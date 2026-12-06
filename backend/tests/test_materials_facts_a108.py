"""六期 A108 第三段：资料入库后调研访谈 Agent 抽事实进答案池（来源“资料抽取”，待核对、不自动确认），
与客户自评不一致的按答案池冲突规则成为 ⑧ 现场追问点（台账 followups、访谈议程冲突项）；
解析未完重试、已抽过不重抽、疑似注入的资料不送模型、Agent 失败不落数据、审计不记原文。"""
import json
import secrets

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Job, MaterialReceipt, Project, SurveyAnswer, SurveyPack
from app.project import materials, survey
from app.services import jobs, storage

from .conftest import create_user, logged_in_client

SID = secrets.randbelow(900) + 100
Q1, Q2 = f"SOC-MFA-{SID}", f"SOC-MFB-{SID}"
DOC_TEXT = "SOC 值班制度（虚拟）：7×24 小时三班值守，交接班有记录。"


@pytest.fixture()
def proj(monkeypatch):
    code = f"MAF-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        db.add(Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard"))
        db.commit()
        survey.import_bank(db, [
            {"id": q, "product": "SOC", "domain": "流程", "control_ids": [f"SOC.PRC.{i}"], "kind": "closed",
             "stem": stem, "channel": "self",
             "options": [{"key": "A", "text": "没有"}, {"key": "B", "text": "有并执行"}]}
            for i, (q, stem) in enumerate(((Q1, "是否 7×24 值守"), (Q2, "交接班是否有记录")))])
        p = db.scalar(select(Project).where(Project.code == code))
        pack = SurveyPack(project_id=p.id, code="P-01", pack_hash="z" * 64, tier="standard", qids=[Q1, Q2],
                          created_by="x")
        db.add(pack)
        db.flush()
        for q, v in ((Q1, "A"), (Q2, "B")):          # 客户自评：Q1 自评“没有”，Q2 自评“有并执行”
            db.add(SurveyAnswer(project_id=p.id, pack_id=pack.id, qid=q, control="SOC.PRC", respondent_role="安全负责人",
                                kind="closed", value=v, fact_status="pending", channel="self_assess", source="self"))
        db.commit()
    box: dict = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda _area, key, data, _ct="": box.setdefault(key, data))
    monkeypatch.setattr(storage, "delete", lambda _area, key: box.pop(key, None))
    c = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    yield code, c
    c.__exit__(None, None, None)


def _agent(monkeypatch, data: dict | Exception, seen: list[str]):
    from app.agents import call
    from app.services import gateway

    def fake(db, agent, message, **kw):
        seen.append(message)
        assert agent == materials.FACTS_AGENT and kw["project"] is not None and kw["parse"] is call.json_object
        if isinstance(data, Exception):
            raise data
        return call.Result(gateway.Completion(text=json.dumps(data), model="m", demo=False), data, "v", "standard")
    monkeypatch.setattr(materials.call, "call", fake)


def _run_facts(code: str) -> list[Job]:
    with SessionLocal() as db:
        todo = db.scalars(select(Job).where(Job.kind == materials.FACTS_JOB, Job.project_code == code,
                                            Job.status == jobs.QUEUED)).all()
        for job in todo:
            jobs.run(db, job)
        return list(db.scalars(select(Job).where(Job.kind == materials.FACTS_JOB, Job.project_code == code)))


def _rows(code: str, source: str) -> list[SurveyAnswer]:
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        return list(db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == pid,
                                                          SurveyAnswer.source == source).order_by(SurveyAnswer.qid)))


def test_intake_extracts_facts_and_conflicts_become_followups(proj, monkeypatch):
    code, c = proj
    monkeypatch.setattr(materials.evidence, "full_text", lambda ev: DOC_TEXT)      # 解析完成
    seen: list[str] = []
    _agent(monkeypatch, {"facts": [{"qid": Q1, "value": "B"}, {"qid": Q2, "value": "B"},
                                   {"qid": "NOPE-1", "value": "A"}, {"qid": Q2, "value": "Z"}]}, seen)
    r = c.post(f"/api/projects/{code}/materials/intake",
               files=[("files", ("M-02 值班制度.txt", DOC_TEXT.encode(), "text/plain"))])
    assert r.status_code == 200 and r.json()["results"][0]["result"] == "stored", r.text
    _run_facts(code)
    assert len(seen) == 1 and Q1 in seen[0] and "是否 7×24 值守" in seen[0] and DOC_TEXT in seen[0]

    got = _rows(code, materials.FACTS_SOURCE)
    assert [(a.qid, a.value, a.channel, a.fact_status, a.text) for a in got] == [
        (Q1, "B", "prefill", "pending", "D-01"), (Q2, "B", "prefill", "pending", "D-01")]   # 非法题号、选项丢弃
    selfs = {a.qid: a for a in _rows(code, "self")}
    assert selfs[Q1].conflict and got[0].conflict                     # 资料说有、自评说没有 → 冲突
    assert not selfs[Q2].conflict and selfs[Q2].fact_status == "pending"   # 一致也不自动确认（Agent 抽取待核对）
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert next(x for x in survey.pool(db, p) if x["qid"] == Q1)["status"] == "conflict"
        assert db.scalar(select(MaterialReceipt.facts_code).where(MaterialReceipt.project_id == p.id,
                                                                  MaterialReceipt.item_code == "M-02")) == "D-01"
    led = c.get(f"/api/projects/{code}/materials").json()
    assert led["followups"] == [{"qid": Q1, "control": "SOC.PRC.0", "question": "是否 7×24 值守",
                                 "self_value": "A", "self_label": "没有", "material_value": "B",
                                 "material_label": "有并执行", "evidence": ["D-01"]}]

    with SessionLocal() as db:                                         # 再排一次：已抽过的不再送模型
        p = db.scalar(select(Project).where(Project.code == code))
        jobs.enqueue(db, materials.FACTS_JOB, {"project": code, "user": "platform"}, created_by="t", project_code=code)
        db.commit()
    _run_facts(code)
    assert len(seen) == 1 and len(_rows(code, materials.FACTS_SOURCE)) == 2
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "project.material_facts",
                                              AuditLog.project_code == code, AuditLog.result == "ok")).first()
        d = json.loads(a.detail)
        assert d["facts"] == 2 and d["conflicts"] == 1 and d["evidence"] == ["D-01"]
        assert "值守" not in a.detail and "值班" not in a.detail        # 审计不记原文、题面


def test_facts_wait_for_parse_skip_quarantine_and_agent_failure(proj, monkeypatch):
    from app.agents import call
    code, c = proj
    texts: dict = {"v": None}
    monkeypatch.setattr(materials.evidence, "full_text", lambda ev: texts["v"])
    seen: list[str] = []
    _agent(monkeypatch, call.AgentUnavailable("x"), seen)
    c.post(f"/api/projects/{code}/materials/intake",
           files=[("files", ("M-02 值班制度.txt", DOC_TEXT.encode(), "text/plain"))])
    job = _run_facts(code)[0]
    assert job.status == jobs.QUEUED and "解析" in job.last_error and not seen      # 还在解析：稍后重试
    texts["v"] = DOC_TEXT
    job = _run_facts(code)[0]
    assert len(seen) == 1 and job.status != jobs.QUEUED and _rows(code, materials.FACTS_SOURCE) == []
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        assert db.scalar(select(MaterialReceipt.facts_code).where(MaterialReceipt.project_id == pid)) == ""
        assert db.scalars(select(AuditLog).where(AuditLog.action == "project.material_facts",
                                                 AuditLog.project_code == code, AuditLog.result == "error")).first()

    monkeypatch.setattr(materials.evidence, "quarantined_codes", lambda db, p: {"D-01"})   # 疑似注入：不送模型
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        out = materials.extract_facts(db, p, "platform")
    assert out["skipped"] == 1 and len(seen) == 1
