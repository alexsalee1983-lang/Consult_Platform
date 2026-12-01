"""五期 A60：事实确认移到 D3 页；D3 可带“待补证”签署；D4 引用待补证事实自动标“把握不大”。

待确认的封闭题事实可标“待补证”（fact_status evidence，只记角色与题号，不记原文）；补证回来照常确认；
待补证不卡 D3 门禁，签署审计记待补证条数；D4 发现的控制项还只有待补证事实时，发现表“符合性初判”自动带“（把握不大）”，
补证确认后自动去掉；非成员 404。"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Finding, Project
from app.models.survey import SurveyAnswer
from app.project import structured, survey

from .test_survey import Q1, Q2, _answers, _bank, _client, _project  # noqa: F401  (_bank 是 autouse 夹具)
from .conftest import create_user, logged_in_client, survey_pack


def _returned(code: str, c) -> None:
    pack = survey_pack(code)
    r = c.post(f"/api/projects/{code}/survey/packs/{pack['code']}/results",
               json={"pack_hash": pack["pack_hash"], "responses": [_answers("SOC 主管")]})
    assert r.status_code == 201, r.text


def _fact(code: str, qid: str) -> SurveyAnswer:
    with SessionLocal() as db:
        return db.scalar(select(SurveyAnswer).join(Project, Project.id == SurveyAnswer.project_id)
                         .where(Project.code == code, SurveyAnswer.qid == qid))


def test_mark_evidence_then_confirm():
    code = _project("standard")
    c = _client(code)
    _returned(code, c)
    f = _fact(code, Q1)
    r = c.post(f"/api/projects/{code}/survey/facts/{f.id}/need-evidence")
    assert r.status_code == 200, r.text
    assert r.json()["fact_status"] == "evidence"
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.action == "survey.need_evidence",
                                                AuditLog.project_code == code)).all()
        assert len(log) == 1 and "告警" not in str(log[0].detail)
        p = db.scalar(select(Project).where(Project.code == code))
        assert survey.evidence_controls(db, p) == {f.control}
    assert c.post(f"/api/projects/{code}/survey/facts/{f.id}/need-evidence").status_code == 422   # 已是待补证
    # 补证回来：照常确认
    r = c.post(f"/api/projects/{code}/survey/facts/{f.id}/confirm", json={"confirmed_role": "信息科技部负责人"})
    assert r.status_code == 200 and r.json()["fact_status"] == "confirmed"
    with SessionLocal() as db:
        assert survey.evidence_controls(db, db.scalar(select(Project).where(Project.code == code))) == set()


def test_d4_finding_marked_doubtful():
    code = _project("standard")
    c = _client(code)
    _returned(code, c)
    f1, f2 = _fact(code, Q1), _fact(code, Q2)
    assert c.post(f"/api/projects/{code}/survey/facts/{f1.id}/need-evidence").status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add_all([Finding(project_id=p.id, fid="F-01", control_code=f1.control, domain="流程", item="告警分级",
                            current="有分级表", conclusion="部分符合"),
                    Finding(project_id=p.id, fid="F-02", control_code=f2.control, domain="组织", item="交接班",
                            current="有记录", conclusion="符合")])
        db.commit()
        data = structured.with_findings(db, p, {"summary": "概述", "domains": [], "findings": []})
        rows = {x["fid"]: x for x in data["findings"]}
        assert rows["F-01"]["doubt"] is True and rows["F-02"]["doubt"] is False
        body = "\n".join(b for _, b in structured.render("D4", structured.SCHEMAS["D4"].model_validate(data)))
        assert "部分符合（把握不大）" in body and "符合（把握不大）" not in body.replace("部分符合（把握不大）", "")


def test_need_evidence_non_member_404():
    code = _project("standard")
    c = _client(code)
    _returned(code, c)
    f = _fact(code, Q1)
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.post(f"/api/projects/{code}/survey/facts/{f.id}/need-evidence").status_code == 404
