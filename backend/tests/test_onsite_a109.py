"""六期 A109：现场访谈与观察（app/project/onsite.py）。

本场逐题快捷点选、现场提示（与自评冲突）、追问建议、观察点记 O-xx、guard 实时打码原文不入平台；
结束本场 → 内部纪要 I-xx、待补证进 ⑦ 催收（collection 事件 + 事实待补证）、冲突进 ⑨（issues 事件）；
授权未签回拒绝（A104）、严格档拒绝；审计不记原文；非成员 404。"""
import secrets
from pathlib import Path

import pytest

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Evidence, MeetingEvent, Project, SurveyAnswer, SurveyPack
from app.project import meetings, onsite, survey

from .conftest import create_user, logged_in_client, survey_pack

ROLE = "安全负责人"
DAY = "2027-03-08"
SECRET = "管理员口令 password=Xy9#kLm2Qw7"


@pytest.fixture(scope="module", autouse=True)
def _bank():
    root = Path(__file__).resolve().parents[2] / "knowledge" / "question_bank"
    with SessionLocal() as db:
        survey.import_bank(db, survey.load_bank_file(root / "soc.yaml"))


def _project(tier: str = "standard", intake: bool = False) -> str:
    code = f"OS-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        db.add(Project(code=code, service="SOC 运营体系设计", industry="银行", tier=tier, intake=intake))
        db.commit()
    survey_pack(code)
    return code


def _client(code: str):
    return logged_in_client(app, create_user(("consultant",), {code: "manager"}))


def _self_conflict(code: str, qid: str) -> None:
    """答案池里该题：自评答 A、资料预填答 B（冲突），另有一条待确认事实。"""
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        pack = db.scalar(select(SurveyPack).where(SurveyPack.project_id == p.id))
        for role, ch, src, v in ((ROLE, "self_assess", "self", "A"), ("运营值班", "onsite", "oral", "B")):
            db.add(SurveyAnswer(project_id=p.id, pack_id=pack.id, qid=qid, control="c", respondent_role=role,
                                kind="closed", value=v, fact_status="pending", channel=ch, source=src, conflict=True))
        db.commit()


def test_view_picks_prompts_suggestions_and_points():
    code = _project()
    c = _client(code)
    r = c.get(f"/api/projects/{code}/survey/onsite", params={"role": ROLE})
    assert r.status_code == 200, r.text
    v = r.json()
    assert [p["label"] for p in v["picks"]] == ["符合", "部分", "不符合", "不清楚", "要证据"]
    assert v["questions"], "提纲卡应有主问题"
    q = v["questions"][0]
    assert set(q["suggestions"]) == set(onsite.PICKS) and all(q["suggestions"][k] for k in onsite.PICKS)
    assert all(p["text"].startswith("现场查看：") and p["qid"] for p in v["observation_points"])
    _self_conflict(code, q["qid"])
    q2 = next(x for x in c.get(f"/api/projects/{code}/survey/onsite", params={"role": ROLE}).json()["questions"]
              if x["qid"] == q["qid"])
    kinds = {t["kind"] for t in q2["prompts"]}
    assert {"conflict", "self_assess"} <= kinds
    assert any("与自评核对" in s for s in q2["suggestions"]["partial"])
    assert c.get(f"/api/projects/{code}/survey/onsite", params={"role": "不存在的角色xyz"}).status_code in (200, 404)


def test_mask_realtime_not_stored():
    code = _project()
    c = _client(code)
    r = c.post(f"/api/projects/{code}/survey/onsite/mask", json={"text": f"值班记录在共享盘，{SECRET}"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["masked"] and "Xy9#kLm2Qw7" not in out["text"] and "【此处已打码】" in out["text"] and out["text"].startswith("值班记录在共享盘")
    assert c.post(f"/api/projects/{code}/survey/onsite/mask", json={"text": "日志保留 180 天"}).json()["masked"] is False
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code)).all()
        assert logs and all("Xy9#kLm2Qw7" not in (a.detail or "") for a in logs)


def test_finish_minutes_observations_collection_issues():
    code = _project()
    c = _client(code)
    v = c.get(f"/api/projects/{code}/survey/onsite", params={"role": ROLE}).json()
    q1 = v["questions"][0]["qid"]
    q2 = v["questions"][1]["qid"] if len(v["questions"]) > 1 else q1
    _self_conflict(code, q1)
    point = (v["observation_points"] or [{"qid": q1}])[0]["qid"]
    body = {"role": ROLE, "day": DAY,
            "picks": [{"qid": q1, "pick": "evidence", "note": f"说有分级表，{SECRET}"},
                      {"qid": q2, "pick": "partial", "note": "只覆盖总行", "conflict": True}],
            "observations": [{"qid": point, "text": "值班台看到工单系统按级别计时"}],
            "extra": "客户希望下周补一次运维访谈"}
    bad = c.post(f"/api/projects/{code}/survey/onsite/finish", json={**body, "picks": [{"qid": "NOPE", "pick": "yes"}]})
    assert bad.status_code == 422
    assert c.post(f"/api/projects/{code}/survey/onsite/finish",
                  json={**body, "picks": [{"qid": q1, "pick": "maybe"}]}).status_code == 422
    r = c.post(f"/api/projects/{code}/survey/onsite/finish", json=body)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["interview"].startswith("I-") and out["observations"][0]["code"].startswith("O-")
    assert out["to_collection"] == [q1] and set(out["to_issues"]) == {q1, q2}
    assert out["masked_categories"]
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        note = db.scalar(select(Evidence).where(Evidence.project_id == p.id, Evidence.code == out["interview"]))
        assert note.interviewee_role == ROLE and "Xy9#kLm2Qw7" not in note.content
        assert "待补证" in note.content and "与自评冲突" in note.content and "要证据" in note.content
        targets = sorted(e.target for e in db.scalars(select(MeetingEvent).where(MeetingEvent.project_id == p.id)))
        assert targets == ["collection", "issues", "issues"]
        assert db.scalar(select(SurveyAnswer.fact_status).where(SurveyAnswer.project_id == p.id,
                                                                SurveyAnswer.channel == "onsite")) == "evidence"
        ev = meetings.events(db, p, "collection")
        assert ev[0]["key"] == q1 and ev[0]["value"].startswith("现场要证据")
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code)).all()
        assert all("Xy9#kLm2Qw7" not in (a.detail or "") and "只覆盖总行" not in (a.detail or "") for a in logs)
    today = c.post(f"/api/projects/{code}/survey/onsite/today",
                   json={"people": [{"name": "虚拟甲", "role": ROLE}, {"name": "虚拟乙", "role": "运营值班"}],
                         "window": {"start": DAY, "end": DAY}, "day": DAY})
    assert today.status_code == 200, today.text
    s = {x["role"]: x["done"] for x in today.json()["sessions"]}
    assert s == {ROLE: True, "运营值班": False}
    # 会议列表能看到这场（A103 通用件），类别名正常
    m = c.get(f"/api/projects/{code}/meetings")
    assert m.status_code == 200 and any(x["kind"] == "onsite" and x["kind_name"] == "现场访谈" for x in m.json()["items"])
    one = c.get(f"/api/projects/{code}/meetings/{out['meeting_id']}")
    assert one.status_code == 200 and {i["category_name"] for i in one.json()["items"]} == {"现场访谈"}


def test_refused_without_auth_strict_and_nonmember():
    lead_code = _project(intake=True)                     # 新流程项目、授权书未签回
    c = _client(lead_code)
    q = c.get(f"/api/projects/{lead_code}/survey/onsite", params={"role": ROLE}).json()["questions"][0]["qid"]
    body = {"role": ROLE, "day": DAY, "picks": [{"qid": q, "pick": "yes"}]}
    r = c.post(f"/api/projects/{lead_code}/survey/onsite/finish", json=body)
    assert r.status_code == 422 and "授权书未签回" in str(r.json()["detail"])
    strict = _project("strict")
    cs = _client(strict)
    assert cs.post(f"/api/projects/{strict}/survey/onsite/finish", json=body).status_code == 422
    assert cs.post(f"/api/projects/{strict}/survey/onsite/mask", json={"text": "x"}).status_code == 422
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{lead_code}/survey/onsite", params={"role": ROLE}).status_code == 404
    assert other.post(f"/api/projects/{lead_code}/survey/onsite/finish", json=body).status_code == 404
