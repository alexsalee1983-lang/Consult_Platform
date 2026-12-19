"""五期 A59：调研助手只用已发布的 D2。

生成调研包不再对外暴露（POST survey/packs 405，包只在 D2 生成时内部生成）；
现场填答取已发布 D2 的调研包（GET survey/d2/pack，D2 未发布 409、非成员 404）；
D2 签署后现场议程与 D2 现场访谈只按发布那一包的题收窄，草稿期重生成留下的旧包题不再进议程。"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Project, SurveyPack
from app.project import agenda, d2pack, survey

from .test_d2pack import QS, TAG, _bank, _d2, _env, _project, _sign_d1  # noqa: F401  (_bank、_env 是 autouse 夹具)


def _publish(code: str) -> None:
    with SessionLocal() as db:
        _d2(db, code).status = "signed"
        db.commit()


def test_no_external_pack_creation():
    code, c, me = _project()
    assert c.post(f"/api/projects/{code}/survey/packs").status_code == 405
    with SessionLocal() as db:
        assert not survey.list_packs(db, db.scalar(select(Project).where(Project.code == code)))


def test_fill_only_from_published_d2():
    code, c, me = _project()
    r = c.get(f"/api/projects/{code}/survey/d2/pack")
    assert r.status_code == 409 and "D2" in r.json()["detail"]
    _sign_d1(code, me)                      # 生成 D2（内部生成调研包），尚未签署
    assert c.get(f"/api/projects/{code}/survey/d2/pack").status_code == 409
    _publish(code)
    r = c.get(f"/api/projects/{code}/survey/d2/pack")
    assert r.status_code == 200, r.text
    pack = r.json()
    assert [q["qid"] for q in pack["questions"]] == QS
    assert survey.pack_hash({k: v for k, v in pack.items() if k != "pack_hash"}) == pack["pack_hash"]
    r = c.post(f"/api/projects/{code}/survey/packs/{pack['code']}/results", json={
        "pack_hash": pack["pack_hash"], "responses": [{"respondent_role": "运营值班", "answers": [{"qid": QS[0], "value": "B"}]}]})
    assert r.status_code == 201, r.text


def test_agenda_scoped_to_published_pack():
    code, c, me = _project()
    with SessionLocal() as db:            # 草稿期旧包里有一道后来被“不访谈范围”去掉的题
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(SurveyPack(project_id=p.id, code="P-00", pack_hash="0" * 64, tier=p.tier, qids=[QS[4]], created_by="platform"))
        db.commit()
    _sign_d1(code, me)
    _publish(code)
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        latest = survey.list_packs(db, p)[-1]
        latest.qids = QS[:4]
        db.commit()
        plan = agenda.build(db, p)
        assert plan["counts"]["questions"] == 4
        assert all(i["qid"] != QS[4] for r in plan["roles"] for s in agenda.SECTIONS for i in r[s])
        assert {x["role"] for x in agenda.d2_interview(db, p)} == {r["role"] for r in plan["roles"]}
        assert d2pack.interview_live is agenda.d2_interview


def test_d2_pack_non_member_404():
    code, c, me = _project()
    other, oc, _ = _project()
    assert oc.get(f"/api/projects/{code}/survey/d2/pack").status_code == 404
    assert TAG


def test_results_import_survives_ask_refresh_failure(monkeypatch):
    """issue 1680①：导入已提交后追问刷新失败只记日志，导入照常返回 201。"""
    from app.project import collect_summary

    def boom(*_a, **_k):
        raise RuntimeError("虚拟失败")

    monkeypatch.setattr(collect_summary, "refresh_survey_asks", boom)
    code, c, me = _project()
    _sign_d1(code, me)
    _publish(code)
    pack = c.get(f"/api/projects/{code}/survey/d2/pack").json()
    r = c.post(f"/api/projects/{code}/survey/packs/{pack['code']}/results", json={
        "pack_hash": pack["pack_hash"], "responses": [{"respondent_role": "运营值班", "answers": [{"qid": QS[0], "value": "B"}]}]})
    assert r.status_code == 201, r.text
