"""六期 A112：差距判定清单——程序初判打分、默认只看“需你看”、人点选判定或再补证、不符合 / 部分自动出发现卡。只用虚拟数据。"""
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Confirmation, Finding, Project, SurveyAnswer, SurveyPack
from app.project import gap_judgement as gj

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    c.username = user[0]
    yield code, c
    c.__exit__(None, None, None)


def _ans(p: Project, pack: SurveyPack, qid: str, control: str, status: str, role: str = "运营负责人",
         conflict: bool = False) -> SurveyAnswer:
    return SurveyAnswer(project_id=p.id, pack_id=pack.id, qid=qid, control=control, respondent_role=role,
                        kind="closed", value="A", fact_status=status, conflict=conflict)


def _seed(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        pack = SurveyPack(project_id=p.id, code="P-01", pack_hash="0" * 64, tier="standard", qids=[], created_by="t")
        db.add(pack)
        db.flush()
        db.add_all([
            # 高风险：不符合 + 高优先级
            Finding(project_id=p.id, fid="F-01", control_code="G-01", domain="值守", item="7×24 值守", current="夜间无人值守",
                    conclusion="unmet", agent_conclusion="unmet", impact="高", likelihood="高", priority="高",
                    basis_clause="5.1", basis_version="2024", recommendation="建立夜间值守", evidence_refs=["O-01"]),
            # 平稳：符合、有依据、事实已确认 → 不需你看
            Finding(project_id=p.id, fid="F-02", control_code="G-02", domain="告警", item="统一工单", current="已建",
                    conclusion="met", impact="低", likelihood="低", basis_clause="5.2", basis_version="2024",
                    evidence_refs=["O-02"]),
            # 知识勉强：没有依据条款
            Finding(project_id=p.id, fid="F-03", control_code="G-03", domain="度量", item="指标", current="部分有",
                    conclusion="partial", impact="低", likelihood="中", recommendation="补指标", evidence_refs=["O-03"]),
            # 有冲突的事实
            Finding(project_id=p.id, fid="F-04", control_code="G-04", domain="演练", item="年度演练", current="有记录",
                    conclusion="met", impact="低", likelihood="低", basis_clause="5.4", basis_version="2024",
                    evidence_refs=["O-04"]),
            # 单一来源低置信：只有一份待确认事实
            Finding(project_id=p.id, fid="F-05", control_code="G-05", domain="资产", item="资产台账", current="有台账",
                    conclusion="met", impact="低", likelihood="低", basis_clause="5.5", basis_version="2024",
                    evidence_refs=["O-05"]),
            # 已签署：不进清单
            Finding(project_id=p.id, fid="F-06", control_code="G-06", domain="其他", item="x", current="x",
                    conclusion="unmet", priority="高", status="signed"),
            _ans(p, pack, "Q-02", "G-02", "confirmed"),
            _ans(p, pack, "Q-04", "G-04", "pending", conflict=True),
            _ans(p, pack, "Q-04", "G-04", "pending", role="网络负责人", conflict=True),
            _ans(p, pack, "Q-05", "G-05", "pending"),
        ])
        db.commit()


def test_rule_score():
    assert gj.rule_score("met") == 1.0 and gj.rule_score("partial") == 0.5 and gj.rule_score("unmet") == 0.0
    assert gj.rule_score("na") is None and gj.rule_score("") is None


def test_default_view_only_needs_review(proj):
    code, c = proj
    _seed(code)
    r = c.get(f"/api/projects/{code}/gap-judgement")
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["total"] == 5 and v["needs_review"] == 4
    reasons = {x["fid"]: x["reasons"] for x in v["items"]}
    assert set(reasons) == {"F-01", "F-03", "F-04", "F-05"}
    assert "high_risk" in reasons["F-01"] and "weak_basis" in reasons["F-03"]
    assert "conflict" in reasons["F-04"] and "single_source" in reasons["F-05"]
    x = next(i for i in v["items"] if i["fid"] == "F-01")
    assert x["score"] == 0.0 and x["pending_check"] is True and x["reason_text"]
    allv = c.get(f"/api/projects/{code}/gap-judgement?all=true").json()
    assert [i["fid"] for i in allv["items"]] == ["F-01", "F-02", "F-03", "F-04", "F-05"]
    # 发现卡：每个不符合 / 部分一张（含已签署），与 D4 发现表条数一致
    assert [(k["fid"], k["risk_level"]) for k in v["cards"]] == [("F-01", "高"), ("F-03", "低"), ("F-06", "高")]
    k = v["cards"][0]
    assert set(k) >= {"current", "gap", "basis", "impact", "risk_level", "direction"}
    text = str(v)
    assert "测评结论" not in text and "认证" not in text


def test_judge_and_more_evidence(proj):
    code, c = proj
    _seed(code)
    base = f"/api/projects/{code}/gap-judgement"
    assert c.post(f"{base}/F-01", json={"action": "judge", "conclusion": "bogus"}).status_code == 422
    assert c.post(f"{base}/F-01", json={"action": "x"}).status_code == 422
    assert c.post(f"{base}/F-06", json={"action": "judge", "conclusion": "met"}).status_code == 409
    assert c.post(f"{base}/F-99", json={"action": "judge", "conclusion": "met"}).status_code == 404
    r = c.post(f"{base}/F-03", json={"action": "judge", "conclusion": "unmet"})
    assert r.status_code == 201 and r.json()["op"] == "judge"
    r = c.post(f"{base}/F-05", json={"action": "evidence"})
    assert r.status_code == 201 and r.json()["op"] == "evidence"
    v = c.get(base).json()
    assert {x["fid"] for x in v["items"]} == {"F-01", "F-04", "F-05"}       # F-03 已人判，离开清单
    assert next(x for x in v["items"] if x["fid"] == "F-05")["conclusion"] == "insufficient"
    assert [k["fid"] for k in v["cards"]] == ["F-01", "F-03", "F-06"]
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        f3 = db.scalar(select(Finding).where(Finding.project_id == p.id, Finding.fid == "F-03"))
        assert f3.conclusion == "unmet" and f3.status == "confirmed"
        card = db.scalar(select(Confirmation).where(Confirmation.project_id == p.id, Confirmation.kind == "证据不足"))
        assert card is not None and card.title.startswith("F-05") and card.status == "open"
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "gap.judgement",
                                                AuditLog.project_code == code)))
        assert len(logs) == 2 and "夜间" not in str([(x.detail) for x in logs])


def test_non_member_404(proj):
    code, _ = proj
    other = create_user(("consultant",), {})
    with logged_in_client(app, other) as c2:
        assert c2.get(f"/api/projects/{code}/gap-judgement").status_code == 404


def _fake_agent(monkeypatch, reasons: list[dict]) -> dict:
    from app.agents import call
    from app.services import storage

    objs: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, ct="": objs.__setitem__(f"{area}:{key}", data))
    monkeypatch.setattr(storage, "get", lambda area, key: objs[f"{area}:{key}"])
    seen: dict = {}

    def fake(db, code, message, **kw):
        seen.update(code=code, message=message)
        return call.Result(completion=type("C", (), {"demo": False})(), data={"reasons": reasons},
                           version="v", level="standard")

    monkeypatch.setattr(call, "call", fake)
    return seen


def test_agent_reasons_replace_rule_text(proj, monkeypatch):
    """#818②：理由由 Agent（compliance-basis，经 agents/call.py）补，仍标待核对；没给的、不在清单的仍用程序理由兜底。"""
    code, c = proj
    _seed(code)
    seen = _fake_agent(monkeypatch, [{"fid": "F-01", "reason": "夜间无人值守，与 5.1 要求的 7×24 值守存在差距"},
                                     {"fid": "F-02", "reason": "不在清单"}, {"fid": "F-04", "reason": ""}, "bad"])
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        from app.models import User
        u = db.scalar(select(User).where(User.username == c.username))
        out = gj.run_reasons(db, u, p)
    assert out == {"reasons": 1, "demo": False}
    assert seen["code"] == "compliance-basis" and "F-01" in seen["message"] and "F-02" not in seen["message"]
    v = c.get(f"/api/projects/{code}/gap-judgement").json()
    x = {i["fid"]: i for i in v["items"]}
    assert x["F-01"]["reason_source"] == "agent" and x["F-01"]["reason_text"].startswith("夜间无人值守")
    assert x["F-01"]["pending_check"] is True
    assert x["F-04"]["reason_source"] == "rule" and x["F-04"]["reason_text"].startswith("符合性初判")
    assert v["reasons_job"]["status"] == ""


def test_start_reasons_endpoint(proj, monkeypatch):
    code, c = proj
    base = f"/api/projects/{code}/gap-judgement/reasons"
    from app.services import storage

    monkeypatch.setattr(storage, "enabled", lambda: False)
    _seed(code)
    assert c.post(base).status_code == 503
    _fake_agent(monkeypatch, [])
    r = c.post(base)
    assert r.status_code == 202 and r.json()["job_id"]
    v = c.get(f"/api/projects/{code}/gap-judgement").json()
    assert v["reasons_job"]["status"] == "queued"
    with SessionLocal() as db:
        assert db.scalar(select(AuditLog).where(AuditLog.action == "gap.reasons")) is not None
