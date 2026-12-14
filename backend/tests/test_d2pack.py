"""五期 A58：D2 调研包三件（app/project/d2pack.py）。

D2 组件 5→3（资料清单、客户自评、现场访谈）；D1 签署后自动生成（作者 platform、内部生成调研包、以签署人名义发起评审）；
生成依据（重点深挖、不访谈范围、受访人）改了未签署时立即重新生成，已签署不动；严格档不收受访人；
D2 有未处理卡片不自动提交，卡片清完自动提交；发布后现场访谈按答案池收窄；非成员 404；删除项目一并删依据。"""
import secrets
from pathlib import Path

import pytest
import yaml
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Confirmation, Deliverable, Job, Project, QualityReview, SignOff, User
from app.models.survey import D2Basis, SurveyPack
from app.project import autoflow, confirmations, d2pack, quality, survey
from app.seed import DELIVERABLES

from .conftest import create_user, logged_in_client

REPO = Path(__file__).resolve().parents[2]
TAG = "".join(secrets.choice("ABCDEFGHJKLMNP") for _ in range(4))
OPTS = [{"key": "A", "level": 1, "text": "没有"}, {"key": "B", "level": 3, "text": "有并执行"}]
QS = [f"SOC-D{TAG}-00{i}" for i in range(1, 6)]
BANK = [
    {"id": QS[0], "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.01"], "kind": "closed",
     "stem": f"是否有书面的告警分级规则 {TAG}", "options": OPTS, "respondent_roles": ["运营值班"], "channel": "self"},
    {"id": QS[1], "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.02"], "kind": "closed",
     "stem": f"是否有 7×24 告警值守 {TAG}", "options": OPTS, "respondent_roles": ["运营值班"], "channel": "self"},
    {"id": QS[2], "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.03"], "kind": "closed",
     "stem": f"交接班怎么交接未处理完的告警 {TAG}", "options": OPTS, "respondent_roles": ["运营值班"],
     "channel": "onsite"},
    {"id": QS[3], "product": "SOC", "domain": "组织与人员", "control_ids": ["SOC.ORG.01"], "kind": "open",
     "stem": f"三年内希望安全运营做到什么程度 {TAG}", "respondent_roles": ["管理层"], "channel": "discussion"},
    {"id": QS[4], "product": "SOC", "domain": "组织与人员", "control_ids": ["SOC.ORG.02"], "kind": "closed",
     "stem": f"安全运营由谁牵头 {TAG}", "options": OPTS, "respondent_roles": ["安全负责人"], "channel": "self"},
]


@pytest.fixture(scope="module", autouse=True)
def _bank():
    with SessionLocal() as db:
        survey.import_bank(db, BANK)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(get_settings(), "auto_flow", True)
    monkeypatch.setattr(get_settings(), "survey_spot_rate", 0.0)
    # 只用本文件的题（题库里可能还有别的测试导入的 SOC 题）
    real = survey.select_questions
    monkeypatch.setattr(survey, "select_questions", lambda db, p: [q for q in real(db, p) if q.qid in QS])
    yield
    # 本文件项目排队的评审任务不留给后面的测试（五产品端到端的 _work() 会领走，打乱模拟模型请求计数）
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.project_code.like("D2P-%"), Job.status == "queued")):
            db.delete(j)
        db.commit()


def _project(tier: str = "standard") -> tuple[str, object, str]:
    code = f"D2P-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier=tier)
        p.deliverables = [Deliverable(code=f"D{i + 1}", title=t) for i, t in enumerate(DELIVERABLES)]
        db.add(p)
        db.commit()
    user = create_user(("consultant",), {code: "manager"})
    return code, logged_in_client(app, user), user[0]


def _sign_d1(code: str, username: str) -> None:
    """走 quality.sign（门禁打桩），验证签署挂钩。"""
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d1 = next(d for d in p.deliverables if d.code == "D1")
        d1.status, d1.revision = "review", 1
        r = QualityReview(project_id=p.id, deliverable_id=d1.id, revision=1, status="done", created_by="x")
        db.add(r)
        db.flush()
        db.add(SignOff(project_id=p.id, deliverable_id=d1.id, action="submit", revision=1, versions={},
                       review_id=r.id, actor="x"))
        db.commit()
        user = db.scalar(select(User).where(User.username == username))
        orig = quality.gate
        quality.gate = lambda db_, d: quality.Gate(ok=True, reasons=[], review=r, waived=0)
        try:
            quality.sign(db, user, p, d1)
        finally:
            quality.gate = orig


def _d2(db, code: str) -> Deliverable:
    p = db.scalar(select(Project).where(Project.code == code))
    return next(d for d in p.deliverables if d.code == "D2")


def _bodies(code: str) -> list[str]:
    with SessionLocal() as db:
        d2 = _d2(db, code)
        return [s.versions[-1].body for s in d2.sections]


def test_products_d2_three_components():
    for stem in ("soc", "ire", "iso", "nsg", "dsm"):
        cfg = yaml.safe_load((REPO / "products" / f"{stem}.yaml").read_text(encoding="utf-8"))
        assert [c["name"] for c in cfg["outputs"]["D2"]] == list(d2pack.TITLES), stem
        d2 = next(d for d in cfg["deliverables"] if d["code"] == "D2")
        assert d2["outline"] == list(d2pack.TITLES), stem
    assert not (REPO / "products" / "forms" / "D2.yaml").exists()


def test_not_before_d1_signed():
    code, c, _ = _project()
    r = c.get(f"/api/projects/{code}/survey/d2")
    assert r.status_code == 200 and r.json()["status"] == "等 D1 签署"
    r = c.put(f"/api/projects/{code}/survey/d2/basis", json={"focus": "夜间值守", "interviewees": {"运营值班": "王某"}})
    assert r.status_code == 200, r.text
    assert _bodies(code) == []                        # D1 没签：只存依据，不生成


def test_d1_signed_generates_three_and_basis_regenerates():
    code, c, me = _project()
    c.put(f"/api/projects/{code}/survey/d2/basis", json={"focus": "夜间与节假日告警值守",
                                                          "exclude": "管理层", "interviewees": {"运营值班": "王某"}})
    _sign_d1(code, me)
    with SessionLocal() as db:
        d2 = _d2(db, code)
        assert [s.title for s in d2.sections] == list(d2pack.TITLES)
        assert {s.versions[-1].author for s in d2.sections} == {"platform"}
        assert db.scalar(select(SurveyPack).where(SurveyPack.project_id == d2.project_id)) is not None
        assert quality.writers(d2) == (set(), set())                     # 平台写的不算起草人
        rev = d2.revision
        audit = db.scalar(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "d2.generate"))
        assert audit.result == "allowed" and "王某" not in audit.detail and "夜间" not in audit.detail
    mats, selfeval, interview = _bodies(code)
    assert "| 资料 | 提供方 | 是否必需 |" in mats and "口令、密钥" in mats
    assert f"是否有书面的告警分级规则 {TAG}" in selfeval and "交接班" not in selfeval   # 现场题卡不进自评
    assert "| 运营值班 | 王某 |" in interview and f"交接班怎么交接未处理完的告警 {TAG}" in interview
    assert "管理层" not in interview and "夜间与节假日告警值守" in interview          # 不访谈范围去掉角色
    assert "补问与现场小结" in interview and "另有 2 题只需对方确认一句" in interview
    st = c.get(f"/api/projects/{code}/survey/d2").json()
    assert "补填受访人：安全负责人" in st["todo"] and "管理层" not in st["roles"]

    r = c.put(f"/api/projects/{code}/survey/d2/basis", json={"focus": "夜间与节假日告警值守", "exclude": "管理层",
                                                             "interviewees": {"运营值班": "赵某"}})
    assert r.status_code == 200
    assert "| 运营值班 | 赵某 |" in _bodies(code)[2]
    with SessionLocal() as db:
        assert _d2(db, code).revision > rev
        assert len(db.scalars(select(SurveyPack).where(SurveyPack.project_id == _d2(db, code).project_id)).all()) == 1


def test_basis_guard_and_strict():
    code, c, _ = _project()
    r = c.put(f"/api/projects/{code}/survey/d2/basis", json={"focus": "口令 password=Abc12345!xyz 在 10.1.2.3"})
    assert r.status_code == 422
    with SessionLocal() as db:
        assert db.scalar(select(D2Basis).join(Project, Project.id == D2Basis.project_id)
                         .where(Project.code == code)) is None
    code, c, _ = _project("strict")
    r = c.put(f"/api/projects/{code}/survey/d2/basis", json={"interviewees": {"运营值班": "王某"}})
    assert r.status_code == 422 and "严格保护" in r.json()["detail"]


def test_submitted_d2_not_pulled_back_by_d1_sign():
    """D2 已提交待签署（review）时，D1 签署 / 兜底扫描不重新生成、不把它拉回起草中（CI 五产品端到端）。"""
    code, c, me = _project()
    with SessionLocal() as db:
        d2 = _d2(db, code)
        d2.status = "review"
        db.commit()
    _sign_d1(code, me)
    with SessionLocal() as db:
        d2 = _d2(db, code)
        assert d2.status == "review" and not d2.sections
        assert isinstance(d2pack.scan(db), list) and _d2(db, code).status == "review"


def test_signed_d2_not_regenerated_and_live_interview():
    code, c, me = _project()
    _sign_d1(code, me)
    with SessionLocal() as db:
        d2 = _d2(db, code)
        d2.status = "signed"
        db.commit()
    r = c.put(f"/api/projects/{code}/survey/d2/basis", json={"focus": "新重点"})
    assert r.status_code == 409
    st = c.get(f"/api/projects/{code}/survey/d2").json()
    assert st["status"] == "已发布 · 等客户回传" and st["editable"] is False and st["interview"] == []
    # 客户自评回传：运营值班两题已答 → 现场只剩快速确认，当面问的只剩现场题卡
    pack = c.get(f"/api/projects/{code}/survey/packs").json()[0]
    r = c.post(f"/api/projects/{code}/survey/packs/{pack['code']}/results", json={
        "pack_hash": pack["pack_hash"], "channel": "self_assess",
        "responses": [{"respondent_role": "运营值班", "answers": [{"qid": QS[0], "value": "B"}, {"qid": QS[1], "value": "A"}]}]})
    assert r.status_code == 201, r.text
    live = {x["role"]: x for x in c.get(f"/api/projects/{code}/survey/d2").json()["interview"]}
    duty = live["运营值班"]
    assert duty["quick"] == 2 and [a["text"] for a in duty["ask"]] == [f"交接班怎么交接未处理完的告警 {TAG}"]


def test_open_d2_card_blocks_auto_submit_until_resolved():
    code, c, me = _project()
    _sign_d1(code, me)
    with SessionLocal() as db:
        d2 = _d2(db, code)
        p = d2.project
        r = QualityReview(project_id=p.id, deliverable_id=d2.id, revision=d2.revision, status="done", created_by=me)
        card = Confirmation(project_id=p.id, kind="范围确认", title="不访谈外包服务商与定制项冲突", agent="平台",
                            deliverable_code="D2", options=[{"key": "A", "text": "保留"}], status="open")
        db.add_all([r, card])
        db.commit()
        orig = quality.gate
        quality.gate = lambda db_, d: quality.Gate(ok=True, reasons=[], review=r, waived=0)
        try:
            assert autoflow.after_review(db, r) is False
            assert _d2(db, code).status == "drafting"
            user = db.scalar(select(User).where(User.username == me))
            confirmations.resolve(db, user, card, choice="A")
            db.expire_all()
            assert _d2(db, code).status == "review"
        finally:
            quality.gate = orig


def test_review_requested_after_generation():
    code, c, me = _project()
    _sign_d1(code, me)
    with SessionLocal() as db:
        d2 = _d2(db, code)
        reviews = db.scalars(select(QualityReview).where(QualityReview.deliverable_id == d2.id)).all()
        jobs = db.scalars(select(Job).where(Job.project_code == code)).all()
        blocked = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                    AuditLog.action == "d2.generate")).all()
    # 评审 Agent 就绪时排上评审；没就绪也不影响生成（门禁会拦着，autoflow 兜底）
    assert reviews or not jobs
    assert all(a.result == "allowed" for a in blocked)


def test_delete_project_removes_basis():
    code, c, _ = _project()
    c.put(f"/api/projects/{code}/survey/d2/basis", json={"interviewees": {"运营值班": "王某"}})
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        survey.delete_for_project(db, p.id)
        db.commit()
        assert db.scalar(select(D2Basis).where(D2Basis.project_id == p.id)) is None


def test_scan_fills_missing_d2():
    code, c, _ = _project()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        next(d for d in p.deliverables if d.code == "D1").status = "signed"
        db.commit()
        assert code in d2pack.scan(db)
        assert code not in d2pack.scan(db)              # 已有正文不再生成


def test_d2_no_manual_edit_api():
    """D2 自动内容没有人工编辑入口：大纲与章节 PUT 一律 409，正文不变。"""
    code, c, me = _project()
    base = f"/api/projects/{code}/deliverables/D2"
    r = c.put(f"{base}/outline", json={"titles": ["手写一章"]})
    assert r.status_code == 409 and "生成依据" in r.json()["detail"]
    assert c.put(f"{base}/sections/1", json={"body": "手写正文"}).status_code == 409
    with SessionLocal() as db:
        assert not _d2(db, code).sections
    assert c.put(f"/api/projects/{code}/deliverables/D1/outline", json={"titles": ["一"]}).status_code == 200


def test_card_exclusions_drop_domain_questions():
    """五期 A77：要点卡不包含项点名的评估域，D2 不出该域的题（D1 没有正文时用要点卡）。"""
    from app.models import ContractCard

    code, c, me = _project()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(ContractCard(project_id=p.id, version=1, basis_kind="manual", status="checked", created_by="t",
                            fields={"exclusions": {"value": "组织与人员", "state": "verified", "source": "合同"}}))
        db.commit()
    _sign_d1(code, me)
    joined = "\n".join(_bodies(code))
    assert f"是否有书面的告警分级规则 {TAG}" in joined
    assert f"安全运营由谁牵头 {TAG}" not in joined and f"三年内希望安全运营做到什么程度 {TAG}" not in joined
