"""六期 v3.5 5.15（#1585）：现场调研三条后端——访谈 5 标签、两段式场次与收尾、要点与收工确认、取证矩阵与第六条关口。

验收对照总成 v3.5 5.15.1～5.15.6；虚拟客户数据，项目用 test_deliverables._new_project 现建。
"""
import json
import secrets
from datetime import date

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import (AuditLog, MaterialReceipt, Meeting, Project, ProjectTerm, ResearchAsk, ResearchPoint,
                        SurveyAnswer, SurveyPack, SurveyQuestion)
from app.project import research, stages
from app.services import jobs

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project

DAY = date(2026, 12, 21)        # 周一


@pytest.fixture()
def proj():
    code = _new_project()
    lu = create_user(("consultant",), {code: "member"})
    lead = logged_in_client(app, lu)
    su = create_user(("consultant",), {code: "member"})
    scribe = logged_in_client(app, su)
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    yield code, lead, scribe, pm, lu[0], su[0]
    for c in (lead, scribe, pm):
        c.__exit__(None, None, None)


def _base(code: str) -> str:
    return f"/api/projects/{code}/research"


def _session(c, code: str, kind: str = "interview", dept: str = "信息科技部", lead: str = "", scribe: str = "",
             day: date = DAY, start: bool = True) -> dict:
    r = c.post(f"{_base(code)}/sessions", json={"kind": kind, "dept": dept, "role_layer": "管理层",
                                                "day": day.isoformat(), "lead": lead, "scribe": scribe})
    assert r.status_code == 201, r.text
    s = r.json()
    if start:
        r = c.post(f"{_base(code)}/sessions/{s['id']}/start")
        assert r.status_code == 200, r.text
        s = r.json()
    return s


def _note(c, code: str, mid: int, tag: str, status: int = 201, **kw) -> dict:
    r = c.post(f"{_base(code)}/sessions/{mid}/notes", json={"tag": tag, **kw})
    assert r.status_code == status, r.text
    return r.json()


def _mark(c, code: str, mid: int, kind: str, checkpoint: str, result: str = "", status: int = 200) -> dict:
    r = c.post(f"{_base(code)}/sessions/{mid}/marks", json={"kind": kind, "checkpoint": checkpoint, "result": result,
                                                            "label": f"题卡 {checkpoint}"})
    assert r.status_code == status, r.text
    return r.json()


def _wrap(c, code: str, mid: int, status: int = 200, **body) -> dict:
    r = c.post(f"{_base(code)}/sessions/{mid}/wrap", json=body)
    assert r.status_code == status, r.text
    return r.json()


def _run_jobs() -> None:
    with SessionLocal() as db:
        while jobs.run_once(db, "test-worker", kinds=[research.JOB_KIND]):
            pass


def _project(db, code: str) -> Project:
    return db.scalar(select(Project).where(Project.code == code))


def _survey(code: str, controls: dict[str, tuple[str, str]]) -> None:
    """controls：检查点 → (source, value)；source oral 为问卷、extract 为资料抽取。"""
    with SessionLocal() as db:
        p = _project(db, code)
        qids = []
        for cp in controls:
            qid = f"T-{secrets.token_hex(3).upper()}"
            db.add(SurveyQuestion(qid=qid, control=cp, kind="closed", text="虚拟题", options=[]))
            qids.append(qid)
        pack = SurveyPack(project_id=p.id, code=f"P-{secrets.token_hex(2)}", pack_hash="x", tier="standard",
                          qids=qids, created_by="t")
        db.add(pack)
        db.flush()
        for qid, (cp, (source, value)) in zip(qids, controls.items()):
            if value:
                db.add(SurveyAnswer(project_id=p.id, pack_id=pack.id, qid=qid, control=cp, respondent_role="管理层",
                                    kind="closed", value=value, source=source, fact_status="confirmed"))
        db.commit()


def test_interview_tags_and_anchor(proj):
    code, lead, _, _, _, _ = proj
    s = _session(lead, code)
    assert [t["name"] for t in s["tag_names"]] == ["现状事实", "证据线索", "疑似差距", "待追问·转其他部门", "敏感措辞"]
    assert [t["hotkey"] for t in s["tag_names"]] == [1, 2, 3, 4, 5]
    card = _mark(lead, code, s["id"], "card", "CP-ORG-01")
    n = _note(lead, code, s["id"], "现状事实", text="每季度开一次安全例会", card_id=card["id"])
    assert n["key"] == "fact" and n["checkpoint"] == "CP-ORG-01" and n["checkpoint_by"] == "default"
    n2 = _note(lead, code, s["id"], "fact", text="有值班表", checkpoint="CP-OPS-02")
    assert n2["checkpoint_by"] == "user"
    _note(lead, code, s["id"], "decision", status=422, text="客户会标签不能用")        # 两套标签不混用
    r = lead.post(f"{_base(code)}/sessions/{s['id']}/items/{n['id']}/checkpoint", json={"checkpoint": "CP-ORG-02",
                                                                                        "rev": 0})
    assert r.status_code == 200 and r.json()["checkpoint_by"] == "user" and r.json()["rev"] == 1
    r = lead.post(f"{_base(code)}/sessions/{s['id']}/items/{n['id']}/checkpoint", json={"checkpoint": "X", "rev": 0})
    assert r.status_code == 409                                                       # 乐观锁
    obs = _session(lead, code, kind="observe")
    _note(lead, code, obs["id"], "fact", status=422, text="观察场次不收速记标签")
    _note(lead, code, s["id"], "fact", status=422, text="管理口令是 P@ssw0rd123，服务器 10.1.2.3")   # 红线 3


def test_tech_session_only_deep(proj):
    code, lead, *_ = proj
    r = lead.post(f"{_base(code)}/sessions", json={"kind": "tech", "dept": "信息科技部"})
    assert r.status_code == 422


def test_wrap_one_transaction(proj):
    code, lead, scribe, pm, lu, su = proj
    s = _session(lead, code, lead=lu, scribe=su)
    nxt = _session(lead, code, dept="信息科技部", day=date(2026, 12, 23), start=False)
    other = _session(lead, code, dept="运营管理部", day=date(2026, 12, 23), start=False)
    _mark(lead, code, s["id"], "card", "CP-1", "confirmed")
    _mark(lead, code, s["id"], "card", "CP-2", "need_evidence")
    left = _mark(lead, code, s["id"], "card", "CP-3")                    # 没问完
    dropped = _mark(lead, code, s["id"], "card", "CP-4")
    _note(lead, code, s["id"], "lead", text="", lead_name="值班记录表.xlsx", checkpoint="CP-1")
    _note(lead, code, s["id"], "ask", text="告警分级由谁定", checkpoint="CP-5", to_dept="运营管理部")
    _note(lead, code, s["id"], "sensitive", text="别提去年的事件")
    _note(scribe, code, s["id"], "fact", text="告警 7×24 值守", checkpoint="CP-1")

    pv = lead.get(f"{_base(code)}/sessions/{s['id']}/wrap").json()
    assert [r["name"] for r in pv["receivables"]] == ["值班记录表.xlsx", "补证：题卡 CP-2"]
    assert pv["receivables"][0]["due_on"] == "2026-12-24"                # 场次日 + 3 个工作日
    assert {u["item_id"] for u in pv["unasked"]} == {left["id"], dropped["id"]}
    assert "1 条" in pv["points_hint"]

    _wrap(scribe, code, s["id"], status=403)                             # 只有本场主问
    out = _wrap(lead, code, s["id"], unasked=[{"item_id": dropped["id"], "drop": True}])
    assert out["receivables"] == 2 and out["asks"] == 2
    assert out["session"]["status"] == "points_pending" and out["session"]["receivables"] == 2
    with SessionLocal() as db:
        p = _project(db, code)
        codes = sorted(r.item_code for r in db.scalars(select(MaterialReceipt).where(MaterialReceipt.project_id == p.id)))
        assert codes == [f"R-{s['seq']:02d}-01", f"R-{s['seq']:02d}-02"]
        asks = {a.checkpoint: a for a in db.scalars(select(ResearchAsk).where(ResearchAsk.project_id == p.id))}
        assert asks["CP-3"].target_meeting_id == nxt["id"]                # 本部门下一场会前
        assert asks["CP-5"].target_meeting_id == other["id"] and asks["CP-5"].kind == "confirm"   # 目标部门本场先确认
        assert "CP-4" not in asks
        assert db.scalar(select(ProjectTerm.id).where(ProjectTerm.project_id == p.id, ProjectTerm.kind == "avoid"))
    _note(lead, code, s["id"], "fact", status=409, text="收尾后锁定")
    first = lead.get(f"{_base(code)}/sessions/{nxt['id']}").json()["first_confirm"]
    assert {(a["checkpoint"], a["kind"]) for a in first} == {("CP-3", "ask"), ("CP-1", "evidence"), ("CP-2", "evidence")}
    # 没问完的题卡 → 本部门下一场；题卡有说法无证据 → 矩阵缺口“要证据”也派到下一场（5.15.4）
    with SessionLocal() as db:
        logs = [x.detail for x in db.scalars(select(AuditLog).where(AuditLog.action == "research.wrap", AuditLog.project_code == code).order_by(AuditLog.id))]
    assert logs and all("值守" not in x and "值班记录表" not in x for x in logs)   # 红线 4
    assert json.loads(logs[-1])["tags"]["fact"] == 1


def test_ledger_shows_session_receivables(proj):
    code, lead, _, _, lu, _ = proj
    s = _session(lead, code, lead=lu)
    _note(lead, code, s["id"], "lead", lead_name="应急预案.docx", checkpoint="CP-1")
    _wrap(lead, code, s["id"])
    from app.project import materials
    with SessionLocal() as db:
        rows = [r for r in materials.ledger(db, _project(db, code))["items"] if r["code"].startswith("R-")]
    assert [(r["name"], r["required"], r["source"]) for r in rows] == [("应急预案.docx", False, f"S-{s['seq']:02d}")]


def test_points_merge_confirm_and_session_done(proj):
    code, lead, scribe, pm, lu, su = proj
    a = _session(lead, code, lead=lu, scribe=su)
    _note(lead, code, a["id"], "fact", text="告警 7×24 值守", checkpoint="CP-1")
    _note(lead, code, a["id"], "gap", text="没有演练记录", checkpoint="CP-2")
    _note(lead, code, a["id"], "lead", lead_name="排班表.xlsx", checkpoint="CP-1")
    _wrap(lead, code, a["id"])
    _run_jobs()
    pts = lead.get(f"{_base(code)}/points?session={a['id']}").json()
    assert pts["pending"] == 2
    flat = {p["checkpoint"]: p for g in pts["groups"] for p in g["points"]}
    assert flat["CP-1"]["code"] == f"I-{a['seq']:02d}-01" and flat["CP-1"]["lead_names"] == ["排班表.xlsx"]
    assert flat["CP-2"]["kind"] == "gap"
    assert lead.get(f"{_base(code)}/sessions/{a['id']}").json()["points_pending"] == 2

    b = _session(lead, code, dept="运营管理部", lead=lu)
    _note(lead, code, b["id"], "fact", text="告警7×24值守。", checkpoint="CP-1")     # 同一说法跨场合并
    _wrap(lead, code, b["id"])
    _run_jobs()
    with SessionLocal() as db:
        p1 = db.scalar(select(ResearchPoint).where(ResearchPoint.code == flat["CP-1"]["code"],
                                                   ResearchPoint.project_id == _project(db, code).id))
        assert sorted(p1.sessions) == sorted([a["id"], b["id"]]) and len(p1.source_items) == 2

    other = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    r = other.post(f"{_base(code)}/points/{flat['CP-2']['id']}", json={"action": "confirm"})
    assert r.status_code == 403                                           # 非本场主问 / 记录人 / 项目经理
    other.__exit__(None, None, None)
    r = scribe.post(f"{_base(code)}/points/{flat['CP-2']['id']}", json={"action": "edit", "statement": "未见演练记录",
                                                                         "rev": 0})
    assert r.status_code == 200 and r.json()["status"] == "confirmed" and r.json()["rev"] == 1
    r = lead.post(f"{_base(code)}/points/{flat['CP-2']['id']}", json={"action": "edit", "statement": "x", "rev": 0})
    assert r.status_code == 409
    r = pm.post(f"{_base(code)}/points/confirm-all", json={})
    assert r.status_code == 200 and r.json()["confirmed"] == 1
    for s in (a, b):
        assert lead.get(f"{_base(code)}/sessions/{s['id']}").json()["status"] == "confirmed"


def test_matrix_states_and_gate(proj):
    code, lead, _, pm, lu, _ = proj
    _survey(code, {"CP-A": ("oral", "B"), "CP-B": ("extract", "C"), "CP-C": ("oral", ""), "CP-D": ("oral", "A")})
    s = _session(lead, code, lead=lu)
    o = _session(lead, code, kind="observe", dept="机房", lead=lu)
    _mark(lead, code, o["id"], "obs", "CP-A", "meets")                     # 问卷 + 观察 → 证实
    _mark(lead, code, o["id"], "obs", "CP-C", "not_seen")                  # 未看到 → 未取证
    _mark(lead, code, s["id"], "card", "CP-D", "refuted")                  # 推翻 → 矛盾
    _note(lead, code, s["id"], "fact", text="资料室有台账", checkpoint="CP-B")
    _wrap(lead, code, s["id"])
    _run_jobs()
    mx = lead.get(f"{_base(code)}/matrix").json()
    assert [c["key"] for c in mx["columns"]] == ["survey", "interview:信息科技部", "observe", "docs"]   # 标准深度无技术验证
    rows = {r["checkpoint"]: r for r in mx["rows"]}
    cell = {r: {c["source"]: c for c in rows[r]["cells"]} for r in rows}
    assert cell["CP-A"]["survey"]["state"] == "verified" and cell["CP-A"]["observe"]["state"] == "verified"
    assert rows["CP-A"]["state_name"] == "已证实"
    assert rows["CP-C"]["state"] == "todo"
    assert rows["CP-D"]["state"] == "conflict"
    assert cell["CP-B"]["interview:信息科技部"]["pending"] is True          # 待确认要点虚线框
    assert cell["CP-B"]["docs"]["state"] == "verified"                     # 资料 + 访谈说法（含待确认）
    assert mx["coverage"]["verified"] == 1                                 # 关口只算已确认的
    with SessionLocal() as db:
        missing = stages.phase2_exit_missing(db, _project(db, code))
    assert any("未取证" in x for x in missing) and any("未达 80%" in x for x in missing)
    assert any("待确认" in x for x in missing)
    # 有说法无证据 / 矛盾 → 矩阵追问
    asks = lead.get(f"{_base(code)}/asks").json()["asks"]
    assert any(a["checkpoint"] == "CP-D" and a["kind"] == "confirm" and a["origin"] == "matrix" for a in asks)

    # 抽屉
    d = lead.get(f"{_base(code)}/matrix/cell", params={"checkpoint": "CP-A", "source": "observe"}).json()
    assert d["refs"] and d["refs"][0]["result"] == "符合"
    # 人改格子、整行放弃、阈值
    r = lead.post(f"{_base(code)}/matrix/cell", json={"checkpoint": "CP-C", "source": "*", "state": "waived"})
    assert r.status_code == 422                                            # 要写理由
    assert lead.post(f"{_base(code)}/matrix/cell", json={"checkpoint": "CP-C", "source": "*", "state": "waived",
                                                         "note": "客户不在本期范围"}).status_code == 200
    for cp in ("CP-B", "CP-D"):
        assert lead.post(f"{_base(code)}/matrix/cell", json={"checkpoint": cp, "source": "survey",
                                                             "state": "verified"}).status_code == 200
    rows = {r["checkpoint"]: r for r in lead.get(f"{_base(code)}/matrix").json()["rows"]}
    assert rows["CP-B"]["cells"][0]["manual"] is True
    assert lead.post(f"{_base(code)}/coverage-threshold", json={"value": 0.5}).status_code == 403
    assert pm.post(f"{_base(code)}/coverage-threshold", json={"value": 0.4}).status_code == 422
    assert pm.post(f"{_base(code)}/coverage-threshold", json={"value": 0.5}).status_code == 200
    pm.post(f"{_base(code)}/points/confirm-all", json={})
    with SessionLocal() as db:
        missing = stages.phase2_exit_missing(db, _project(db, code))
        cov = research.matrix(db, _project(db, code))["coverage"]
    assert cov["threshold"] == 0.5 and cov["waived"] == ["CP-C"]
    assert not any("未取证" in x or "未达" in x or "待确认" in x for x in missing), missing
    # 恢复
    assert lead.post(f"{_base(code)}/matrix/cell", json={"checkpoint": "CP-B", "source": "survey",
                                                         "state": None}).status_code == 200


def test_gate_not_applied_without_sessions(proj):
    code, *_ = proj
    with SessionLocal() as db:
        assert research.gate_missing(db, _project(db, code)) == []


def test_strict_no_note_text():
    code = _new_project("strict")
    lu = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, lu)
    try:
        s = _session(c, code, lead=lu[0])
        _note(c, code, s["id"], "fact", status=422, text="现状描述")
        assert _note(c, code, s["id"], "fact", checkpoint="CP-1")["text"] == ""
    finally:
        c.__exit__(None, None, None)


def test_non_member_404(proj):
    code, lead, *_ = proj
    s = _session(lead, code)
    out = logged_in_client(app, create_user(("consultant",), {}))
    try:
        assert out.get(f"{_base(code)}/sessions").status_code == 404
        assert out.get(f"{_base(code)}/matrix").status_code == 404
        assert out.post(f"{_base(code)}/sessions/{s['id']}/notes", json={"tag": "fact"}).status_code == 404
    finally:
        out.__exit__(None, None, None)
    other = _new_project()
    with SessionLocal() as db:                                            # 别的项目的场次也 404
        assert db.get(Meeting, s["id"]).project_id != _project(db, other).id
    assert lead.get(f"{_base(code)}/sessions/999999").status_code == 404


def test_daily_summary(proj):
    code, lead, _, _, lu, _ = proj
    s = _session(lead, code, lead=lu, day=research.bj_today())
    _session(lead, code, day=date(2030, 1, 2), start=False)
    _note(lead, code, s["id"], "fact", text="有台账", checkpoint="CP-1")
    _wrap(lead, code, s["id"])
    _run_jobs()
    lead.post(f"{_base(code)}/points/confirm-all", json={})
    d = lead.get(f"{_base(code)}/daily").json()
    assert d["sessions"] == 1 and d["points"]["confirmed"] == 1 and d["next_day"] == "2030-01-02"
    assert "场次 1 场" in d["text"] and "有台账" not in d["text"]


def test_cancel_retargets_asks(proj):
    code, lead, _, _, lu, _ = proj
    s = _session(lead, code, lead=lu)
    n1 = _session(lead, code, day=date(2026, 12, 22), start=False)
    n2 = _session(lead, code, day=date(2026, 12, 28), start=False)
    _mark(lead, code, s["id"], "card", "CP-9")
    _wrap(lead, code, s["id"])
    assert lead.get(f"{_base(code)}/asks").json()["asks"][0]["target_session"] == n1["id"]
    assert lead.post(f"{_base(code)}/sessions/{n1['id']}/cancel").status_code == 200
    ask = next(a for a in lead.get(f"{_base(code)}/asks").json()["asks"] if a["checkpoint"] == "CP-9")
    assert ask["target_session"] == n2["id"]
