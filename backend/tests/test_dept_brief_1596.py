"""六期 A239（issue 1596）：现场调研 › 场次 › 会前 ① 部门问卷汇总切片与场次回收台账切片。

依据总成 v3.5 5.13.3“会前：收敛到这个部门”① 与演示 v10 p59-onsite 会前段；场次沿用 #1585 的 /research/sessions/{mid}：
自评雷达（实线本部门、虚线其他部门均值）、矛盾（本部门与其他部门答案不一致）、“不清楚”、有证据但资料缺失；
回收台账按场次（该场部门）过滤。程序聚合、免审，只读不落库。
"""
from datetime import date

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import Project
from app.models.survey import SelfEvalPack, SurveyAnswer, SurveyPack, SurveyQuestion
from app.project import materials

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_source_map_1529 import KEY, _put

OPTS5 = [{"key": k, "label": f"{n} 级"} for n, k in enumerate("ABCDE", start=1)]
QS = {  # 题号：(控制项, 控制域, 资料来源)
    "DBR-RSK-001": ("RSK-1", "风险评估", []),
    "DBR-RSK-002": ("RSK-2", "风险评估", [{"source": "风险评估报告"}]),
    "DBR-LOG-001": ("LOG-1", "日志", [{"source": "日志留存制度"}]),
    "DBR-LOG-002": ("LOG-2", "日志", [{"source": "日志审计记录"}]),
}


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    yield code, c
    c.__exit__(None, None, None)


def _seed(code: str) -> None:
    """虚拟客户：审计部、信息科技部两个部门；问卷答案覆盖矛盾、不清楚、有证据缺资料三类。"""
    with SessionLocal() as db:
        for qid, (ctl, dom, pre) in QS.items():
            if db.scalar(select(SurveyQuestion).where(SurveyQuestion.qid == qid)) is None:
                db.add(SurveyQuestion(qid=qid, control=ctl, kind="closed", text="题面", options=OPTS5,
                                      variants={"_meta": {"domain": dom, "prefill": [p["source"] for p in pre]}}))
        pid = db.scalar(select(Project.id).where(Project.code == code))
        pack = SurveyPack(project_id=pid, code="P-01", pack_hash="h" * 64, tier="standard", qids=list(QS), created_by="t")
        db.add(pack)
        db.flush()
        db.add(SelfEvalPack(project_id=pid, pack_id=pack.id, code="S-01", respondent_role="审计部", pack_hash="h" * 64,
                            qids=list(QS), due_date=date(2026, 12, 20), status="imported", created_by="t"))
        db.add(SelfEvalPack(project_id=pid, pack_id=pack.id, code="S-02", respondent_role="信息科技部",
                            pack_hash="h" * 64, qids=list(QS), due_date=date(2026, 12, 20), status="sent", created_by="t"))

        def ans(role: str, qid: str, value: str, **kw) -> None:
            db.add(SurveyAnswer(project_id=pid, pack_id=pack.id, qid=qid, control=QS[qid][0], respondent_role=role,
                                kind="closed", value=value, channel=kw.get("channel", "self_assess"),
                                source=kw.get("source", "self"), fact_status=kw.get("fact_status", "pending")))

        ans("审计部", "DBR-RSK-001", "B")                     # 2 级，与信息科技部 4 级矛盾
        ans("信息科技部", "DBR-RSK-001", "D")
        ans("审计部", "DBR-RSK-002", "C")                     # 3 级，有资料来源但没收到资料 → 有证据缺资料
        ans("审计部", "DBR-LOG-001", "X")                     # 不清楚
        ans("审计部", "DBR-LOG-002", "D")                     # 有资料预填答案 → 不算缺资料
        ans("资料预填", "DBR-LOG-002", "", channel="prefill", source="document", fact_status="prefill")
        ans("审计部", "DBR-RSK-001", "E", fact_status="superseded")   # 被取代的不算
        db.commit()


def _depts(c, code: str) -> list[int]:
    """全景登记两个部门，按 #1585 建两场访谈（审计部、信息科技部），返回场次 id。"""
    _put(c, code, KEY, "审计部｜张某\n信息科技部｜王某")
    return [_mk(c, code, d) for d in ("审计部", "信息科技部")]


def _mk(c, code: str, dept: str) -> int:
    r = c.post(f"/api/projects/{code}/research/sessions",
               json={"kind": "interview", "dept": dept, "role_layer": "管理层", "day": "2026-12-14"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _url(code: str, mid: int, what: str = "brief") -> str:
    return f"/api/projects/{code}/research/sessions/{mid}/{what}"


def test_session_brief_radar_contradiction_unclear_missing(proj):
    code, c = proj
    s1, s2 = _depts(c, code)
    _seed(code)
    r = c.get(_url(code, s1))
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["session"]["id"] == s1 and b["dept"] == "审计部"
    assert "name" not in b["session"] and "张某" not in r.text                 # 不带受访人姓名
    radar = {a["axis"]: a for a in b["radar"]}
    assert set(radar) == {"风险评估", "日志"}
    assert radar["风险评估"]["mine"] == 0.5 and radar["风险评估"]["others"] == 0.8    # (2+3)/2/5 · 4/5
    assert radar["日志"]["mine"] == 0.8 and radar["日志"]["others"] is None
    assert [x["qid"] for x in b["contradictions"]] == ["DBR-RSK-001"]
    con = b["contradictions"][0]
    assert con["mine"] == [2] and con["others"] == [{"dept": "信息科技部", "levels": [4]}]
    assert [x["qid"] for x in b["unclear"]] == ["DBR-LOG-001"]
    assert [x["qid"] for x in b["evidence_missing"]] == ["DBR-RSK-002"]
    assert b["evidence_missing"][0]["sources"] == ["风险评估报告"]
    assert b["counts"] == {"answered": 4, "contradictions": 1, "unclear": 1, "evidence_missing": 1}
    assert b["fill_in"] == {"unanswered": 0, "packs": ["S-01"]}


def test_fill_in_counts_unanswered_questions(proj):
    """该部门问卷没回或答得不全 → 会前显示“陪填问卷（N 题未答）”（5.13.3、5.13.4）。"""
    code, c = proj
    s1, s2 = _depts(c, code)
    _seed(code)
    b = c.get(_url(code, s2)).json()
    assert b["fill_in"] == {"unanswered": 3, "packs": ["S-02"]}                 # S-02 四题只答了 1 题


def test_other_dept_session_sees_mirror(proj):
    code, c = proj
    s1, s2 = _depts(c, code)
    _seed(code)
    b = c.get(_url(code, s2)).json()
    assert b["dept"] == "信息科技部"
    con = b["contradictions"][0]
    assert con["mine"] == [4] and con["others"] == [{"dept": "审计部", "levels": [2]}]
    assert b["unclear"] == [] and b["counts"]["answered"] == 1


def test_session_ledger_filters_to_session_dept(proj, monkeypatch):
    code, c = proj
    s1, s2 = _depts(c, code)
    _seed(code)
    monkeypatch.setattr(materials, "items", lambda p: [
        materials.Item("M-01", "风险评估报告", "审计部负责人", True),
        materials.Item("M-02", "日志留存制度", "信息科技部", True)])
    b = c.get(_url(code, s1, "ledger")).json()
    assert b["dept"] == "审计部"
    assert [x["code"] for x in b["materials"]] == ["M-01"]
    assert [x["code"] for x in b["surveys"]] == ["S-01"]
    assert b["counts"]["materials"] == 1 and b["counts"]["surveys"] == 1
    b2 = c.get(_url(code, s2, "ledger")).json()
    assert [x["code"] for x in b2["materials"]] == ["M-02"] and [x["code"] for x in b2["surveys"]] == ["S-02"]


def test_session_missing_404_and_no_dept_422(proj):
    code, c = proj
    _seed(code)
    assert c.get(_url(code, 999999)).status_code == 404
    assert c.get(_url(code, 999999, "ledger")).status_code == 404
    r = c.get(_url(code, _mk(c, code, "")))                          # 场次没填部门
    assert r.status_code == 422 and "部门" in r.json()["detail"]


def test_non_member_404(proj):
    code, c = proj
    s1, _ = _depts(c, code)
    _seed(code)
    other = create_user(("consultant",), {})
    with logged_in_client(app, other) as c2:
        assert c2.get(_url(code, s1)).status_code == 404
        assert c2.get(_url(code, s1, "ledger")).status_code == 404
