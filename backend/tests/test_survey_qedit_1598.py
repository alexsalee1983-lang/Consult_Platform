"""六期 A241（#1598）：调研准备 › 问卷页签页内增删改与增量补发（总成 v3.5 5.13.2，app/project/survey_qedit.py）。

按部门分页签；行内改题干 / 选项 / 角色 / 跳题，人改标记；拖动排序；加题三种（题库按本部门检查点过滤、Agent 按检查点
出题为草稿待确认、手写必须挂检查点且选项按顺序锚定）；删题只靠问卷取证时提示覆盖下降，可改成访谈或写理由删；
已发放后改动版本 +1，增量补发件只含改动的题，导回按题对位合并保留未改题答案；审计不记原文；非成员 404。"""
import json
import secrets
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.agents import call as call_mod
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Deliverable, Job, Project, SurveyPrepItem, SurveyQIssue
from app.project import client_excel, source_map, survey, survey_qedit
from app.project.selfeval import read_sheets
from app.seed import DELIVERABLES

from .conftest import create_user, logged_in_client

TAG = "".join(secrets.choice("ABCDEFGHJKLMNP") for _ in range(4))
OPTS = [{"key": "A", "level": 1, "text": "没有"}, {"key": "B", "level": 3, "text": "有并执行"}]
QS = [f"SOC-Q{TAG}-00{i}" for i in range(1, 5)]
BANK = [
    {"id": QS[0], "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.01"], "kind": "closed",
     "stem": f"是否有书面的告警分级规则 {TAG}", "options": OPTS, "channel": "self"},
    {"id": QS[1], "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.02"], "kind": "closed",
     "stem": f"是否有 7×24 告警值守 {TAG}", "options": OPTS, "channel": "self"},
    {"id": QS[2], "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.01"], "kind": "closed",
     "stem": f"告警分级规则多久复核一次 {TAG}", "options": OPTS, "channel": "self"},
    {"id": QS[3], "product": "SOC", "domain": "组织", "control_ids": ["SOC.ORG.09"], "kind": "closed",
     "stem": f"安全运营由谁牵头 {TAG}", "options": OPTS, "channel": "self"},
]
SELECTED = QS[:2]
DEPTS = ["运维部", "审计部"]


@pytest.fixture(scope="module", autouse=True)
def _bank():
    with SessionLocal() as db:
        survey.import_bank(db, BANK)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    real = survey.select_questions
    monkeypatch.setattr(survey, "select_questions", lambda db, p: [q for q in real(db, p) if q.qid in SELECTED])
    monkeypatch.setattr(source_map, "departments",
                        lambda db, p: [{"name": n, "contact": "", "active": True, "note": ""} for n in DEPTS])
    yield
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.project_code.like("SQE-%"), Job.status == "queued")):
            db.delete(j)
        db.commit()


@pytest.fixture
def proj():
    code = f"SQE-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        p.deliverables = [Deliverable(code=f"D{i + 1}", title=t) for i, t in enumerate(DELIVERABLES)]
        db.add(p)
        db.commit()
    user = create_user(("consultant",), {code: "manager"})
    c = logged_in_client(app, user)
    assert c.post(f"/api/projects/{code}/survey/prep").status_code == 201
    # 把两道标准题分到运维部
    for it in _view(c, code)["depts"][-1]["rows"]:
        r = c.patch(_u(code, f"/items/{it['id']}"), json={"dept": "运维部"})
        assert r.status_code == 200, r.text
    return code, c


def _u(code: str, tail: str = "") -> str:
    return f"/api/projects/{code}/survey/q{tail}"


def _view(c, code: str) -> dict:
    r = c.get(_u(code))
    assert r.status_code == 200, r.text
    return r.json()


def _dept(c, code: str, name: str) -> dict:
    return next(d for d in _view(c, code)["depts"] if d["dept"] == name)


def _row(c, code: str, name: str, qid: str) -> dict:
    return next(r for r in _dept(c, code, name)["rows"] if r["code"] == qid)


def test_tabs_by_department_and_inline_edit_marks_human(proj):
    # AC-p59-survey-prep-11
    code, c = proj
    v = _view(c, code)
    assert [d["name"] for d in v["depts"]][:2] == DEPTS
    ops = _dept(c, code, "运维部")
    assert [r["code"] for r in ops["rows"]] == SELECTED and ops["label"] == "v1 · 未发放"
    row = _row(c, code, "运维部", QS[0])
    assert row["human"] is True        # 改过部门也算人改
    r = c.patch(_u(code, f"/items/{row['id']}"),
                json={"text": f"告警分级规则是否成文 {TAG}", "options": ["没有", "有但未执行", "有并执行"],
                      "role": "安全运营负责人", "skip_if": "选“没有”跳到 PRC.02"})
    assert r.status_code == 200, r.text
    row = _row(c, code, "运维部", QS[0])
    assert row["text"].startswith("告警分级规则是否成文") and row["role"] == "安全运营负责人"
    assert [(o["key"], o["level"], o["text"]) for o in row["options"]] == [("A", 1, "没有"), ("B", 2, "有但未执行"),
                                                                            ("C", 3, "有并执行")]
    assert row["skip_if"] == "选“没有”跳到 PRC.02" and row["human"] is True
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.action == "survey.qedit", AuditLog.project_code == code)
                         .order_by(AuditLog.id.desc())).first()
        assert "告警分级规则" not in str(log.detail) and "有但未执行" not in str(log.detail)


def test_edit_rejects_sensitive_and_unknown_dept(proj):
    code, c = proj
    row = _row(c, code, "运维部", QS[0])
    assert c.patch(_u(code, f"/items/{row['id']}"), json={"text": "请提供管理员口令"}).status_code == 422
    assert c.patch(_u(code, f"/items/{row['id']}"), json={"dept": "不存在部"}).status_code == 422
    assert c.patch(_u(code, f"/items/{row['id']}"), json={"options": ["只有一个"]}).status_code == 422


def test_reorder_within_department(proj):
    # AC-p59-survey-prep-11
    code, c = proj
    ids = [r["id"] for r in _dept(c, code, "运维部")["rows"]]
    r = c.post(_u(code, "/order"), json={"dept": "运维部", "ids": ids[::-1]})
    assert r.status_code == 200, r.text
    assert [x["id"] for x in _dept(c, code, "运维部")["rows"]] == ids[::-1]
    assert c.post(_u(code, "/order"), json={"dept": "审计部", "ids": ids}).status_code == 422


def test_add_from_bank_filtered_by_department_checkpoints(proj):
    # AC-p59-survey-prep-12
    code, c = proj
    cands = c.get(_u(code, "/bank"), params={"dept": "运维部"}).json()
    assert [x["qid"] for x in cands if x["qid"] in QS] == [QS[2]]          # 只列本部门检查点 SOC.PRC.* 的
    assert QS[3] in [x["qid"] for x in c.get(_u(code, "/bank"), params={"dept": "审计部"}).json()]
    r = c.post(_u(code, "/items"), json={"source": "bank", "dept": "运维部", "qid": QS[2]})
    assert r.status_code == 201, r.text
    row = _row(c, code, "运维部", QS[2])
    assert row["origin"] == "bank" and row["human"] is False and row["position"] == 2


def test_manual_must_hang_checkpoint_and_anchors_options(proj):
    # AC-p59-survey-prep-14
    code, c = proj
    body = {"source": "manual", "dept": "审计部", "text": f"审计发现是否闭环跟踪 {TAG}", "options": ["否", "部分", "是"]}
    assert c.post(_u(code, "/items"), json=body).status_code == 422
    r = c.post(_u(code, "/items"), json={**body, "control": "SOC.AUD.01", "role": "审计负责人"})
    assert r.status_code == 201, r.text
    row = next(x for x in _dept(c, code, "审计部")["rows"] if x["id"] == r.json()["item_id"])
    assert row["origin"] == "custom" and row["human"] is True and row["control"] == "SOC.AUD.01"
    assert [o["level"] for o in row["options"]] == [1, 2, 3] and row["kind"] == "closed"


def test_agent_draft_runs_in_background_and_needs_confirm(proj, monkeypatch):
    # AC-p59-survey-prep-13
    code, c = proj
    assert c.post(_u(code, "/items"), json={"source": "agent", "dept": "审计部"}).status_code == 422   # 先选检查点
    r = c.post(_u(code, "/items"), json={"source": "agent", "dept": "审计部", "control": "SOC.AUD.02"})
    assert r.status_code == 201, r.text
    iid = r.json()["item_id"]
    row = next(x for x in _dept(c, code, "审计部")["rows"] if x["id"] == iid)
    assert row["drafting"] is True and row["draft"] is True
    with SessionLocal() as db:
        job = db.scalars(select(Job).where(Job.project_code == code, Job.kind == survey_qedit.JOB_KIND)).first()
        assert job is not None and json.loads(job.payload)["item"] == iid

    seen: list[str] = []

    def fake(db, agent, message, **kw):
        seen.append(agent)
        return SimpleNamespace(data={"text": f"审计整改是否按期验证 {TAG}", "options": ["没有", "部分", "全部"],
                                     "role": "审计负责人"}, completion=SimpleNamespace(demo=False))
    monkeypatch.setattr(call_mod, "call", fake)
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        from app.models import User
        u = db.scalar(select(User).where(User.username == job.created_by))
        assert survey_qedit.run_draft(db, u, p, iid)["drafted"] == 1
    assert seen == [survey_qedit.AGENT]
    row = next(x for x in _dept(c, code, "审计部")["rows"] if x["id"] == iid)
    assert row["draft"] is True and row["drafting"] is False and len(row["options"]) == 3
    # 草稿不进问卷导出：未确认前整份发放不含它
    assert c.patch(_u(code, f"/items/{iid}"), json={"text": "改"}).status_code == 409
    assert c.post(_u(code, f"/items/{iid}/confirm"), json={"accept": True}).status_code == 200
    row = next(x for x in _dept(c, code, "审计部")["rows"] if x["id"] == iid)
    assert row["draft"] is False and row["human"] is True


def test_agent_draft_sensitive_output_rejected(proj, monkeypatch):
    code, c = proj
    iid = c.post(_u(code, "/items"), json={"source": "agent", "dept": "审计部", "control": "SOC.AUD.03"}).json()["item_id"]
    monkeypatch.setattr(call_mod, "call", lambda db, a, m, **kw: SimpleNamespace(
        data={"text": "请提供完整的 IP 规划", "options": ["有", "无"]}, completion=SimpleNamespace(demo=False)))
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.get(SurveyPrepItem, iid)
        from app.models import User
        user = db.scalar(select(User).where(User.username == u.updated_by))
        assert survey_qedit.run_draft(db, user, p, iid)["rejected"] == 1
    assert iid not in [x["id"] for x in _dept(c, code, "审计部")["rows"]]


def test_delete_questionnaire_only_prompts_and_can_turn_to_interview(proj):
    # AC-p59-survey-prep-15
    code, c = proj
    row = _row(c, code, "运维部", QS[1])                      # SOC.PRC.02 只此一题、无访谈 / 资料
    imp = c.get(_u(code, f"/items/{row['id']}/impact")).json()
    assert imp["questionnaire_only"] is True and imp["prompt"] == "覆盖会下降，改成访谈吗？"
    r = c.post(_u(code, f"/items/{row['id']}/remove"), json={"choice": "interview"})
    assert r.status_code == 200, r.text
    assert QS[1] not in [x["code"] for x in _dept(c, code, "运维部")["rows"]]
    with SessionLocal() as db:
        it = db.get(SurveyPrepItem, row["id"])
        assert it.status == "active" and it.channel == survey_qedit.EVIDENCE
    # 同检查点还有别的问卷题时不提示
    c.post(_u(code, "/items"), json={"source": "bank", "dept": "运维部", "qid": QS[2]})
    row0 = _row(c, code, "运维部", QS[0])
    assert c.get(_u(code, f"/items/{row0['id']}/impact")).json()["questionnaire_only"] is False
    assert c.post(_u(code, f"/items/{row0['id']}/remove"), json={"choice": "delete"}).status_code == 422   # 要写理由
    assert c.post(_u(code, f"/items/{row0['id']}/remove"), json={"choice": "delete", "reason": "与 PRC.01 复核题重复"}
                  ).status_code == 200
    assert QS[0] not in [x["code"] for x in _dept(c, code, "运维部")["rows"]]


def _codes(data: bytes) -> list[str]:
    out = []
    for name, rows in read_sheets(data):
        if name in (client_excel.COVER, client_excel.PROGRESS, client_excel.META):
            continue
        out += [r[0] for r in rows[client_excel.FIRST_ROW:] if r and r[0] and r[0] != client_excel.HEAD[0]]
    return out


def test_issue_then_edit_bumps_version_and_delta_only_changed(proj):
    # AC-p59-survey-prep-11、AC-p59-survey-prep-16
    code, c = proj
    assert c.get(_u(code, "/issue.xlsx"), params={"dept": "运维部", "kind": "delta"}).status_code == 409   # 未发放
    r = c.get(_u(code, "/issue.xlsx"), params={"dept": "运维部", "kind": "full"})
    assert r.status_code == 200, r.text
    v1 = r.content
    assert sorted(_codes(v1)) == sorted(SELECTED)
    d = _dept(c, code, "运维部")
    assert d["issued"] == 1 and d["label"] == "v1 · 已发放" and d["changed"] == 0
    assert c.get(_u(code, "/issue.xlsx"), params={"dept": "运维部", "kind": "full"}).status_code == 409   # 不整份重发
    row = _row(c, code, "运维部", QS[1])
    c.patch(_u(code, f"/items/{row['id']}"), json={"text": f"夜间是否有人值守告警 {TAG}"})
    c.post(_u(code, "/items"), json={"source": "bank", "dept": "运维部", "qid": QS[2]})
    # 排序不算改动
    ids = [x["id"] for x in _dept(c, code, "运维部")["rows"]]
    c.post(_u(code, "/order"), json={"dept": "运维部", "ids": ids[::-1]})
    d = _dept(c, code, "运维部")
    assert d["version"] == 2 and d["changed"] == 2 and d["label"] == "v2 · 改动 2 题 · 只增量补发"
    assert {x["code"] for x in d["rows"] if x["changed"]} == {QS[1], QS[2]}
    r = c.get(_u(code, "/issue.xlsx"), params={"dept": "运维部", "kind": "delta"})
    assert r.status_code == 200, r.text
    assert sorted(_codes(r.content)) == sorted([QS[1], QS[2]])
    assert "%E5%A2%9E%E9%87%8F" in r.headers["content-disposition"] and "_v2.xlsx" in r.headers["content-disposition"]
    d = _dept(c, code, "运维部")
    assert d["issued"] == 2 and d["changed"] == 0
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        rows = db.scalars(select(SurveyQIssue).where(SurveyQIssue.project_id == p.id)).all()
        assert [(x.version, x.kind, len(x.codes)) for x in rows] == [(1, "full", 2), (2, "delta", 2)]
        assert all(len(x.file_hash) == 64 for x in rows)
        # 导回按题对位：v1 答了两题，增量件只覆盖改动的题，没改的题答案保留
        meta = client_excel.read_back(v1, survey_qedit.issue_items(db, p, "运维部", 1))
        assert sorted([a["code"] for a in meta.answers] + meta.missing) == sorted(SELECTED) and not meta.added
        prev = {QS[0]: {"code": QS[0], "value": "B"}, QS[1]: {"code": QS[1], "value": "A"}}
        delta = client_excel.ReadBack(kind="questionnaire", pack="x", items_hash="",
                                      answers=[{"code": QS[1], "value": "B"}, {"code": QS[2], "value": "A"}],
                                      missing=[], added=[], duplicate=[])
        merged = survey_qedit.merge_delta(prev, delta)
        assert merged[QS[0]]["value"] == "B" and merged[QS[1]]["value"] == "B" and merged[QS[2]]["value"] == "A"
        log = db.scalars(select(AuditLog).where(AuditLog.action == "survey.qedit", AuditLog.project_code == code)
                         .order_by(AuditLog.id.desc())).first()
        detail = json.loads(log.detail)
        assert detail.get("op") == "issue_delta" and detail.get("version") == 2


def test_non_member_404():
    other = create_user(("consultant",), {})
    c = logged_in_client(app, other)
    assert c.get(_u("BANK-A")).status_code == 404
