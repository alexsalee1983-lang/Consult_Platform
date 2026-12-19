"""六期 工序 v2 E4（#1505）：回收与汇总——四类进度、到货曲线、回收完成关口六条、问卷规则追问、三类汇总。

虚拟客户数据；项目用 test_deliverables._new_project 现建。
"""
import secrets
from datetime import date

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import AuditLog, Project, ResearchAsk, ResearchCell, SelfEvalPack, SurveyAnswer, SurveyPack, SurveyQuestion
from app.project import collect_summary, materials, research

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def proj():
    code = _new_project()
    c = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    yield code, c
    c.__exit__(None, None, None)


def _p(db, code: str) -> Project:
    return db.scalar(select(Project).where(Project.code == code))


def _url(code: str, tail: str) -> str:
    return f"/api/projects/{code}/collect/{tail}"


def _seed(code: str, n: int = 4, status: str = "imported") -> tuple[list[str], list[str], int]:
    """n 道成熟度题（检查点 C1..Cn），两个受访角色各一份自评包。返回 (题号, 检查点, 调研包编号)。"""
    tag = secrets.token_hex(3).upper()
    qids = [f"E4-{tag}-{i}" for i in range(1, n + 1)]
    cps = [f"CP-{tag}-{i}" for i in range(1, n + 1)]
    with SessionLocal() as db:
        p = _p(db, code)
        for q, cp in zip(qids, cps):
            db.add(SurveyQuestion(qid=q, control=cp, kind="closed", text="虚拟题", options=[]))
        pack = SurveyPack(project_id=p.id, code=f"P-{tag[:4]}", pack_hash="x", tier="standard", qids=qids, created_by="t")
        db.add(pack)
        db.flush()
        for i, role in enumerate(("信息科技部", "运营管理部")):
            db.add(SelfEvalPack(project_id=p.id, pack_id=pack.id, code=f"S-{tag[:3]}{i}", respondent_role=role,
                                pack_hash="x", qids=qids, due_date=date(2026, 12, 25), status=status, created_by="t",
                                imported_at=utcnow() if status == "imported" else None))
        db.commit()
        return qids, cps, pack.id


def _answer(code: str, pack_id: int, qid: str, cp: str, role: str, value: str, source: str = "oral") -> None:
    with SessionLocal() as db:
        db.add(SurveyAnswer(project_id=_p(db, code).id, pack_id=pack_id, qid=qid, control=cp, respondent_role=role,
                            kind="closed", value=value, source=source, fact_status="confirmed"))
        db.commit()


def _cond(c, code: str) -> dict[str, bool]:
    r = c.get(_url(code, "summary"))
    assert r.status_code == 200, r.text
    return {x["key"]: x["ok"] for x in r.json()["gate"]["conditions"]}


def test_score():
    opts = [{"key": "A"}, {"key": "B"}, {"key": "C"}]
    assert collect_summary.score("C", opts) == 2
    assert collect_summary.score("4", []) == 4
    assert collect_summary.score("X", opts) is None and collect_summary.score("", opts) is None


def test_survey_rules_each_trigger_and_idempotent(proj):
    code, c = proj
    qids, cps, pid = _seed(code)
    a, b = "信息科技部", "运营管理部"
    _answer(code, pid, qids[0], cps[0], a, "1")          # 自评低
    _answer(code, pid, qids[0], cps[0], b, "1")
    _answer(code, pid, qids[1], cps[1], a, "5")          # 高分无证据
    _answer(code, pid, qids[1], cps[1], b, "5")
    _answer(code, pid, qids[2], cps[2], a, "2")          # 部门间矛盾（差 2）
    with SessionLocal() as db:                           # 第 4 题：a 答“不清楚”，b 没答
        sp = db.scalar(select(SelfEvalPack).where(SelfEvalPack.pack_id == pid, SelfEvalPack.respondent_role == a))
        sp.unclear_qids = [qids[3]]
        db.commit()
    _answer(code, pid, qids[2], cps[2], b, "4")          # b=4 同时触发高分无证据
    r = c.post(_url(code, "asks/refresh"))
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        refs = {x.origin_ref: x for x in db.scalars(select(ResearchAsk).where(
            ResearchAsk.project_id == _p(db, code).id, ResearchAsk.origin == "survey"))}
    assert f"low:{qids[0]}" in refs and refs[f"low:{qids[0]}"].kind == "ask"
    assert f"noev:{qids[1]}" in refs and refs[f"noev:{qids[1]}"].kind == "evidence"
    assert f"gap:{qids[2]}" in refs and refs[f"gap:{qids[2]}"].kind == "confirm"
    assert f"unclear:{qids[3]}" in refs and refs[f"unclear:{qids[3]}"].checkpoint == cps[3]
    assert all(x.target_meeting_id is None for x in refs.values())     # 没有场次 → 书面追问表
    assert c.post(_url(code, "asks/refresh")).json()["made"] == 0       # 可重复执行
    _answer(code, pid, qids[1], cps[1], a, "5", source="document")     # 补了证据 → 高分无证据自动闭合
    assert c.post(_url(code, "asks/refresh")).json()["closed"] >= 1
    with SessionLocal() as db:
        ask = db.scalar(select(ResearchAsk).where(ResearchAsk.origin_ref == f"noev:{qids[1]}"))
        assert ask.status == "closed"
        logs = [x.detail for x in db.scalars(select(AuditLog).where(AuditLog.action == "research.survey_asks",
                                                                     AuditLog.project_code == code))]
    assert logs and all("虚拟题" not in x and qids[0] not in x for x in logs)   # 红线 4：只记条数


def test_gate_six_conditions_each(proj, monkeypatch):
    code, c = proj
    qids, cps, pid = _seed(code, n=1, status="sent")
    got = _cond(c, code)
    assert set(got) == {"materials", "survey", "sessions", "asks", "conflicts", "coverage"}
    assert got["survey"] is False                                    # 问卷没回
    _answer(code, pid, qids[0], cps[0], "信息科技部", "3")             # 陪填
    _answer(code, pid, qids[0], cps[0], "运营管理部", "3")
    got = _cond(c, code)
    assert got["survey"] is True

    with SessionLocal() as db:                                       # 追问未闭合
        db.add(ResearchAsk(project_id=_p(db, code).id, code="Z-99", checkpoint=cps[0], dept="", kind="ask",
                           text="虚拟追问", origin="note", status="open", created_by="t"))
        db.commit()
    assert _cond(c, code)["asks"] is False
    with SessionLocal() as db:
        db.scalar(select(ResearchAsk).where(ResearchAsk.code == "Z-99", ResearchAsk.project_id == _p(db, code).id)
                  ).status = "dropped"
        db.commit()
    assert _cond(c, code)["asks"] is True

    with SessionLocal() as db:                                       # 有冲突检查点
        db.add(ResearchCell(project_id=_p(db, code).id, checkpoint=cps[0], source="survey", state="conflict", set_by="t"))
        db.commit()
    assert _cond(c, code)["conflicts"] is False
    with SessionLocal() as db:                                       # 整行放弃 / 转后补 = 已处置
        db.add(ResearchCell(project_id=_p(db, code).id, checkpoint=cps[0], source="*", state="waived", note="转后补",
                            set_by="t"))
        db.commit()
    assert _cond(c, code)["conflicts"] is True

    r = c.post(f"/api/projects/{code}/research/sessions", json={"kind": "interview", "dept": "信息科技部",
                                                                 "day": "2026-12-21"})
    assert r.status_code == 201, r.text
    assert _cond(c, code)["sessions"] is False                       # 场次未同步
    assert c.post(f"/api/projects/{code}/research/sessions/{r.json()['id']}/cancel").status_code == 200
    assert _cond(c, code)["sessions"] is True

    monkeypatch.setattr(materials, "required_open", lambda db, p: 2)
    monkeypatch.setattr(research, "gate_missing", lambda db, p: ["已证实检查点 1/5，未达 80%"])
    body = c.get(_url(code, "summary")).json()
    got = {x["key"]: x for x in body["gate"]["conditions"]}
    assert got["materials"]["ok"] is False and "2 项" in got["materials"]["missing"][0]
    assert got["coverage"]["ok"] is False and body["gate"]["ok"] is False


def test_rings_and_curve_match_ledger(proj):
    code, c = proj
    qids, cps, pid = _seed(code, n=1)
    body = c.get(_url(code, "summary")).json()
    rings = {x["key"]: x for x in body["rings"]}
    assert list(rings) == ["materials", "survey", "interview", "observe"]
    with SessionLocal() as db:
        ledger = materials.ledger(db, _p(db, code))["items"]
    got = sum(1 for x in ledger if x["status"] not in materials.CHASE_OPEN)
    assert rings["materials"]["total"] == len(ledger) and rings["materials"]["done"] == got
    assert rings["survey"] == {"key": "survey", "name": "问卷", "total": 2, "done": 2, "ratio": 1.0}
    last = body["curve"][-1]
    assert last["materials"] == got and last["survey"] == 2 and last["total"] == got + 2


def test_digests(proj):
    code, c = proj
    qids, cps, pid = _seed(code, n=2)
    _answer(code, pid, qids[0], cps[0], "信息科技部", "1")
    _answer(code, pid, qids[0], cps[0], "运营管理部", "4")
    body = c.get(_url(code, "digests")).json()
    radar = {x["control"]: x for x in body["survey"]["radar"]}
    assert radar[cps[0]]["avg"] == 2.5 and radar[cps[0]]["n"] == 2
    assert {"qid": qids[0], "control": cps[0]} in body["survey"]["conflicts"]
    assert any(x["qid"] == qids[1] for x in body["survey"]["unanswered"])
    assert body["interview"] == [] and body["observe"] == []


def test_non_member_404(proj):
    code, _ = proj
    out = logged_in_client(app, create_user(("consultant",), {}))
    try:
        assert out.get(_url(code, "summary")).status_code == 404
        assert out.get(_url(code, "digests")).status_code == 404
        assert out.post(_url(code, "asks/refresh")).status_code == 404
    finally:
        out.__exit__(None, None, None)


def _set(code: str, qid: str, role: str, value: str) -> None:
    with SessionLocal() as db:
        a = db.scalar(select(SurveyAnswer).where(SurveyAnswer.project_id == _p(db, code).id, SurveyAnswer.qid == qid,
                                                 SurveyAnswer.respondent_role == role))
        a.value = value
        db.commit()


def _ask(code: str, ref: str) -> ResearchAsk:
    with SessionLocal() as db:
        return db.scalar(select(ResearchAsk).where(ResearchAsk.project_id == _p(db, code).id, ResearchAsk.origin_ref == ref))


def test_rule_retrigger_reopens_only_program_closed(proj):
    """issue 1680③（总成 5.12.11）：规则不再触发由程序闭合的追问，再次触发时重开；人标“放弃”的、
    导入或访谈闭合的不重开。"""
    code, c = proj
    qids, cps, pid = _seed(code, n=3)
    a, b = "信息科技部", "运营管理部"
    for i in range(3):
        _answer(code, pid, qids[i], cps[i], a, "1")
        _answer(code, pid, qids[i], cps[i], b, "1")
    assert c.post(_url(code, "asks/refresh")).json()["made"] >= 3
    with SessionLocal() as db:
        x = db.scalar(select(ResearchAsk).where(ResearchAsk.origin_ref == f"low:{qids[1]}"))
        x.status, x.reason = "dropped", "转后补"
        y = db.scalar(select(ResearchAsk).where(ResearchAsk.origin_ref == f"low:{qids[2]}"))
        y.status, y.closed_at = "closed", utcnow()                     # 访谈中已问清
        db.commit()
    for i in range(3):
        for r in (a, b):
            _set(code, qids[i], r, "3")
    assert c.post(_url(code, "asks/refresh")).json()["closed"] == 1
    assert _ask(code, f"low:{qids[0]}").status == "closed"
    for i in range(3):
        for r in (a, b):
            _set(code, qids[i], r, "1")
    out = c.post(_url(code, "asks/refresh")).json()
    assert out["reopened"] == 1 and out["made"] == 0
    assert _ask(code, f"low:{qids[0]}").status == "open" and _ask(code, f"low:{qids[0]}").closed_at is None
    assert _ask(code, f"low:{qids[1]}").status == "dropped"
    assert _ask(code, f"low:{qids[2]}").status == "closed"
    assert c.post(_url(code, "asks/refresh")).json() == {"made": 0, "closed": 0, "reopened": 0}
    s = c.get(_url(code, "summary")).json()
    assert {x["origin_ref"] for x in s["asks"]} >= {f"low:{qids[0]}"} and s["asks_closed"] == 2
