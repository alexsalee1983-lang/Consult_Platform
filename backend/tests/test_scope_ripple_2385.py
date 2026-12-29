"""六期 #2385（总成 2.12 第 4 条、2.11 断言 4～7）：范围变更纳入后的反向影响补齐。

- 补签扩到授权与告知书：走新立项流程的项目，必签授权的最新签回早于最近一次纳入 → 补签卡列出；新签回即消失；
- 调研准备受影响部门的问卷标“需更新”：变更内容点名的部门，没点名的取全部有题部门；纳入后改题或新发放即清；
  已发放的提示改完只增量补发（版本 +1）。澄清的不影响。只用虚拟客户。
"""
from __future__ import annotations

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.models import Project, ProjectAuthorization
from app.project import intake

from .test_client_docs import _proof
from .test_gates import _auth
from .test_single_source_a248 import _page, _resign, team  # noqa: F401
from .test_survey_qedit_1598 import QS, TAG, _bank, _dept, _env, _row, _u, proj  # noqa: F401


def _decide(c, code: str, request: str, decision: str = "adjust") -> int:
    r = c.post(f"/api/projects/{code}/change-orders", json={"request": request, "kind": "scope", "origin": "驾驶舱"})
    assert r.status_code == 200, r.text
    oid = r.json()["id"]
    r = c.post(f"/api/projects/{code}/change-orders/{oid}/decide", json={"decision": decision})
    assert r.status_code == 200, r.text
    return oid


def _intake(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.intake = True
        db.commit()


def _resign_auth(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        for k in intake.required_auths(p):
            db.add(ProjectAuthorization(project_id=p.id, kind=k, status="signed", signed_on=clock.today(),
                                        version="v2", recorded_by="ripple-test"))
        db.commit()


def test_auth_notice_also_gets_resign_after_scope_change(team):  # noqa: F811
    code, c, m = team
    _intake(code)
    _auth(code)
    assert _proof(c, code, _page("范围与计划确认单 甲方签字"), kind="scope").status_code == 201
    assert _resign(c, code) == []
    oid = _decide(c, code, "客户新增分行范围 BANK-A")
    cards = _resign(c, code)
    assert len(cards) == 1 and f"BG-{oid:02d}" in cards[0]["title"]
    assert "范围与计划确认单" in cards[0]["title"] and "授权与告知书" in cards[0]["title"]
    docs = next(f for f in cards[0]["fields"] if f["name"] == "docs")["value"]
    assert "附件三合同条款" in docs and "附件一（标准保护）" in docs
    assert _resign(m, code) == []                                       # 只给项目经理
    ns = c.get(f"/api/projects/{code}/node-states").json()
    step = next(s for n in ns["nodes"] for s in n["steps"] if s["seg"] == "n1-mat")
    assert any("授权与告知书" in x["what"] for x in step["stale"])

    _resign_auth(code)                                                  # 授权补签回：只剩范围确认单
    cards = _resign(c, code)
    assert len(cards) == 1 and "授权与告知书" not in cards[0]["title"]
    assert _proof(c, code, _page("范围与计划确认单 修订版 甲方签字"), kind="scope").status_code == 201
    assert _resign(c, code) == []


def test_auth_only_resign_without_scope_proof(team):  # noqa: F811
    code, c, _ = team
    _intake(code)
    _auth(code)
    _decide(c, code, "客户新增分行范围 GRID-B")
    cards = _resign(c, code)
    assert len(cards) == 1 and "授权与告知书" in cards[0]["title"] and "范围与计划确认单" not in cards[0]["title"]


def test_old_flow_project_auth_not_resigned(team):  # noqa: F811
    code, c, _ = team                                                   # intake=False：授权台账不生效
    _auth(code)
    _decide(c, code, "客户新增分行范围 MFG-C")
    assert _resign(c, code) == []


def test_named_department_questionnaire_marked_stale_until_edited(proj):  # noqa: F811
    code, c = proj
    assert c.get(_u(code, "/issue.xlsx"), params={"dept": "运维部", "kind": "full"}).status_code == 200
    assert _dept(c, code, "运维部")["stale"] == ""
    oid = _decide(c, code, f"运维部新增夜班巡检范围 {TAG}")
    d = _dept(c, code, "运维部")
    assert f"BG-{oid:02d}" in d["stale"] and "增量补发 v2" in d["stale"]
    assert _dept(c, code, "审计部")["stale"] == ""                      # 没点名的部门不动
    row = _row(c, code, "运维部", QS[1])
    assert c.patch(_u(code, f"/items/{row['id']}"), json={"text": f"夜间巡检是否有人值守 {TAG}"}).status_code == 200
    d = _dept(c, code, "运维部")
    assert d["stale"] == "" and d["label"] == "v2 · 改动 1 题 · 只增量补发"


def test_unnamed_change_marks_all_departments_with_questions(proj):  # noqa: F811
    code, c = proj
    _decide(c, code, f"客户新增一个分中心范围 {TAG}")
    d = _dept(c, code, "运维部")
    assert d["stale"] and "改完再发放" in d["stale"]                     # 未发放：改完再整份发放
    assert _dept(c, code, "审计部")["stale"] == ""                      # 没有题的部门不标
    assert c.get(_u(code, "/issue.xlsx"), params={"dept": "运维部", "kind": "full"}).status_code == 200
    assert _dept(c, code, "运维部")["stale"] == ""                      # 纳入后新发放即清


def test_clarified_change_does_not_mark_questionnaire(proj):  # noqa: F811
    code, c = proj
    _decide(c, code, f"运维部范围口径澄清 {TAG}", decision="clarify")
    assert _dept(c, code, "运维部")["stale"] == ""
