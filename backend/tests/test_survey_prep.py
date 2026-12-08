"""六期 A105：⑥ 调研准备 · 问卷与资料清单（app/project/survey_prep.py）。

按范围选题与资料清单、预填；Agent 改写题面标“待核对”（不索取机密级的改写才收）；默认只看改动；
增删改统一（行内改、从题库加、自建、删除写理由、恢复标准版），人工改动记为候选；选中题详情；质量门；
非成员 404；删除项目一并删除。"""
import secrets
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.agents import call as call_mod
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Deliverable, Job, Project, SurveyAnswer, SurveyPack, SurveyPrepChange, SurveyPrepItem
from app.project import survey, survey_prep
from app.seed import DELIVERABLES
from app.services import jobs

from .conftest import create_user, logged_in_client

TAG = "".join(secrets.choice("ABCDEFGHJKLMNP") for _ in range(4))
OPTS = [{"key": "A", "level": 1, "text": "没有"}, {"key": "B", "level": 3, "text": "有并执行"}]
QS = [f"SOC-P{TAG}-00{i}" for i in range(1, 5)]
BANK = [
    {"id": QS[0], "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.01"], "kind": "closed",
     "stem": f"是否有书面的告警分级规则 {TAG}", "options": OPTS, "channel": "self",
     "prefill": [{"source": "policy_docs"}]},
    {"id": QS[1], "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.02"], "kind": "closed",
     "stem": f"是否有 7×24 告警值守 {TAG}", "options": OPTS, "channel": "onsite"},
    {"id": QS[2], "product": "SOC", "domain": "组织与人员", "control_ids": ["SOC.ORG.01"], "kind": "open",
     "stem": f"三年内希望安全运营做到什么程度 {TAG}", "channel": "discussion"},
    {"id": QS[3], "product": "SOC", "domain": "组织与人员", "control_ids": ["SOC.ORG.02"], "kind": "closed",
     "stem": f"安全运营由谁牵头 {TAG}", "options": OPTS, "channel": "self"},
]
SELECTED = QS[:3]                     # QS[3] 不在范围内，留给“从题库加”


@pytest.fixture(scope="module", autouse=True)
def _bank():
    with SessionLocal() as db:
        survey.import_bank(db, BANK)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    real = survey.select_questions
    monkeypatch.setattr(survey, "select_questions", lambda db, p: [q for q in real(db, p) if q.qid in SELECTED])
    yield
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.project_code.like("SPR-%"), Job.status == "queued")):
            db.delete(j)
        db.commit()


def _project(tier: str = "standard"):
    code = f"SPR-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier=tier)
        p.deliverables = [Deliverable(code=f"D{i + 1}", title=t) for i, t in enumerate(DELIVERABLES)]
        db.add(p)
        db.commit()
    user = create_user(("consultant",), {code: "manager"})
    return code, logged_in_client(app, user)


def _url(code: str, tail: str = "") -> str:
    return f"/api/projects/{code}/survey/prep{tail}"


def _all(c, code: str) -> dict:
    r = c.get(_url(code), params={"view": "all"})
    assert r.status_code == 200, r.text
    return r.json()


def _item(c, code: str, item_code: str) -> dict:
    return next(i for i in _all(c, code)["items"] if i["code"] == item_code)


def _fake_agent(monkeypatch, rewrites: list[dict]) -> list[str]:
    seen: list[str] = []

    def fake(db, code, message, **kw):
        seen.append(code)
        return SimpleNamespace(data={"rewrites": rewrites}, completion=SimpleNamespace(demo=False))
    monkeypatch.setattr(call_mod, "call", fake)
    return seen


def _run_jobs() -> None:
    with SessionLocal() as db:
        while jobs.run_once(db, "test-worker", kinds=[survey_prep.JOB_KIND]):
            pass


def test_sensitive_ask_rule():
    for bad in ("请提供管理员口令", "请列出完整的 IP 地址规划", "请上传网络拓扑图", "请提供身份证号样本"):
        assert "索取机密级" in survey_prep.sensitive_ask(bad), bad
    for ok in ("是否有口令复杂度策略", "请提供口令管理制度", "是否定期轮换密钥", "请提供 IP 地址规划的管理流程",
               "请说明监控对象的类别与数量"):
        assert survey_prep.sensitive_ask(ok) == [], ok


def test_prepare_selects_scope_and_materials_default_changed_view():
    code, c = _project()
    r = c.post(_url(code))
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["added_questions"] == 3 and out["added_materials"] >= 4 and out["rewrite_queued"]
    listing = c.get(_url(code)).json()
    assert listing["view"] == "changed" and listing["items"] == [] and listing["prepared"]
    data = _all(c, code)
    assert {i["code"] for i in data["items"] if i["kind"] == "question"} == set(SELECTED)
    assert any(i["code"] == "M-01" for i in data["items"] if i["kind"] == "material")
    assert data["gate"]["passed"]
    again = c.post(_url(code)).json()            # 重复调用只补缺
    assert again["added_questions"] == 0 and again["added_materials"] == 0 and not again["rewrite_queued"]


def test_prefill_from_answer_pool():
    code, c = _project()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        pack = SurveyPack(project_id=p.id, code="P-01", pack_hash="0", tier="standard", qids=SELECTED, created_by="t")
        db.add(pack)
        db.flush()
        db.add(SurveyAnswer(project_id=p.id, pack_id=pack.id, qid=QS[0], control="SOC.PRC.01", respondent_role="资料预填",
                            kind="closed", value="B", fact_status=survey.PREFILL_STATUS, channel="prefill",
                            source="document"))
        db.commit()
    assert c.post(_url(code)).json()["prefilled"] == 1
    it = _item(c, code, QS[0])
    assert it["prefill"] == "有并执行" and "资料预填" in it["prefill_source"]


def test_agent_rewrite_marks_to_check_and_rejects_sensitive(monkeypatch):
    code, c = _project()
    seen = _fake_agent(monkeypatch, [{"code": QS[0], "text": "贵行有没有写成文件的告警分级规则？"},
                                     {"code": QS[1], "text": "请提供值班系统的管理员口令"},
                                     {"code": "SOC-XXX-999", "text": "不认识的题"}])
    c.post(_url(code))
    _run_jobs()
    assert seen == [survey_prep.AGENT]
    changed = c.get(_url(code)).json()
    assert [i["code"] for i in changed["items"]] == [QS[0]]
    it = changed["items"][0]
    assert it["to_check"] and it["change"] == "to_check" and it["text"].startswith("贵行")
    assert changed["gate"]["to_check"] == 1
    assert _item(c, code, QS[1])["text"] == _item(c, code, QS[1])["std_text"]      # 索取口令的改写不收
    r = c.patch(_url(code, f"/items/{it['id']}"), json={"checked": True})
    assert r.status_code == 200 and not r.json()["to_check"] and r.json()["change"] == "edited"
    with SessionLocal() as db:
        actions = [x.action for x in db.scalars(select(SurveyPrepChange).where(SurveyPrepChange.item_id == it["id"]))]
    assert actions == ["check"]


def test_edit_delete_restore_and_candidates():
    code, c = _project()
    c.post(_url(code))
    it = _item(c, code, QS[1])
    url = _url(code, f"/items/{it['id']}")
    r = c.patch(url, json={"text": "请列出完整的 IP 地址规划"})
    assert r.status_code == 422 and "索取机密级" in r.json()["detail"]
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.action == "survey.prep", AuditLog.project_code == code,
                                                AuditLog.result == "blocked")).all()
        assert log and "IP" not in str(log[-1].detail)
    assert c.patch(url, json={"text": f"夜间和节假日有没有人值守告警 {TAG}"}).json()["change"] == "edited"
    assert c.post(url + "/delete", json={"reason": "  "}).status_code == 422
    r = c.post(url + "/delete", json={"reason": "客户无 7×24 值守安排，访谈中确认"})
    assert r.status_code == 200 and r.json()["status"] == "deleted"
    assert c.patch(url, json={"text": "再改"}).status_code == 409
    changed = c.get(_url(code)).json()
    assert [i["change"] for i in changed["items"]] == ["deleted"]
    assert changed["counts"]["question"] == 2
    r = c.post(url + "/restore")
    assert r.status_code == 200 and r.json()["status"] == "active" and r.json()["text"] == it["std_text"]
    assert c.post(url + "/restore").status_code == 409
    assert c.get(_url(code)).json()["items"] == []
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        acts = [x.action for x in survey_prep.pending_candidates(db, p)]
        assert acts == ["edit", "delete", "restore"]
        assert all(len(x.text_hash) == 64 for x in survey_prep.pending_candidates(db, p))
        client = survey_prep.client_items(db, p, "question")
        assert {x["code"] for x in client} == set(SELECTED)


def test_add_from_bank_and_custom():
    code, c = _project()
    c.post(_url(code))
    bank = c.get(_url(code, "/bank")).json()
    assert QS[3] in [b["qid"] for b in bank] and not set(SELECTED) & {b["qid"] for b in bank}
    r = c.post(_url(code, "/items"), json={"kind": "question", "qid": QS[3]})
    assert r.status_code == 201 and r.json()["origin"] == "bank" and r.json()["change"] == "added"
    assert c.post(_url(code, "/items"), json={"kind": "question", "qid": QS[3]}).status_code == 409
    assert c.post(_url(code, "/items"), json={"kind": "question", "qid": "SOC-NONE-001"}).status_code == 404
    r = c.post(_url(code, "/items"), json={"kind": "question", "text": "安全运营的考核指标有哪些"})
    assert r.status_code == 422 and "评估项" in r.json()["detail"]
    r = c.post(_url(code, "/items"), json={"kind": "question", "text": "安全运营的考核指标有哪些",
                                           "control": "SOC.ORG.03", "domain": "组织与人员"})
    assert r.status_code == 201 and r.json()["origin"] == "custom" and r.json()["code"].startswith("C-")
    r = c.post(_url(code, "/items"), json={"kind": "material", "text": "近一年内部审计报告目录"})
    assert r.status_code == 201
    assert c.post(_url(code, "/items"), json={"kind": "material", "text": "请提供数据库管理员密码"}).status_code == 422
    custom = r.json()
    assert c.post(_url(code, f"/items/{custom['id']}/restore")).status_code == 409
    assert len(c.get(_url(code)).json()["items"]) == 3


def test_detail_controls_basis_answer_to():
    code, c = _project()
    c.post(_url(code))
    q = _item(c, code, QS[0])
    d = c.get(_url(code, f"/items/{q['id']}")).json()
    assert d["controls"] == ["SOC.PRC.01"]
    assert any(QS[0] in b for b in d["basis"]) and any("policy_docs" in b for b in d["basis"])
    assert d["answer_to"][0].startswith("客户自评")
    m = _item(c, code, "M-02")
    d = c.get(_url(code, f"/items/{m['id']}")).json()
    assert "SOC.PRC.01" in d["controls"]                  # M-02 policy_docs 可预填 QS[0]
    assert any("支撑交付件" in a for a in d["answer_to"])


def test_gate_flags_untraceable_question():
    code, c = _project()
    c.post(_url(code))
    it = _item(c, code, QS[2])
    assert c.patch(_url(code, f"/items/{it['id']}"), json={"control": ""}).status_code == 200
    g = c.get(_url(code)).json()["gate"]
    assert not g["passed"] and g["issues"][0]["rule"] == "no_control" and g["issues"][0]["code"] == QS[2]


def test_non_member_404_and_delete_project():
    code, c = _project()
    c.post(_url(code))
    other_code, other = _project()
    assert other.get(_url(code)).status_code == 404
    it = _item(c, code, QS[0])
    assert other.get(_url(code, f"/items/{it['id']}")).status_code == 404
    assert c.get(_url(other_code, f"/items/{it['id']}")).status_code == 404          # 别的项目的条目编号
    c.post(_url(code, f"/items/{it['id']}/delete"), json={"reason": "不适用"})
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        survey.delete_for_project(db, p.id)
        db.commit()
        assert db.scalar(select(SurveyPrepItem).where(SurveyPrepItem.project_id == p.id)) is None
        assert db.scalar(select(SurveyPrepChange).where(SurveyPrepChange.project_id == p.id)) is None
