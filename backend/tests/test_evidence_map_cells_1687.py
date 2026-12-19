"""六期 issue 1687 第 1 条：信息源地图（取证矩阵）人工改主责 / 印证格、“我的改动 · N 格”、逐格与一键恢复 Agent 版本
（演示 v10 p59MxMine / p59MxRestore / p59MxReset）。

- Agent 版本 = 程序推算的格（evidence_map.view 原口径），每格回 agent_role；人改的格回 edited=true，role 为人改值；
- 改格只收 lead / witness / 空（无），部门须是矩阵列、控制项须是矩阵行；改回与 Agent 版本相同即视为恢复；
- 人改格留痕在 survey_prep_changes（action=cell / cell_undo / cell_reset，candidate=none），审计只记控制项与部门；
- 逐格恢复、整表恢复后回到 Agent 版本；summary.edited = 我的改动格数；
- 非项目成员 404。只用虚拟客户。
"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Project
from app.models.survey import SurveyPrepChange

from .conftest import create_user, logged_in_client
from .test_evidence_map_1514 import KEY, _map, _seed, proj  # noqa: F401
from .test_source_map_1529 import _put

U = "/api/projects/{}/survey/prep/map/cell"


def _cells(m: dict, ctl: str) -> dict:
    return {x["dept"]: x for x in next(r for r in m["rows"] if r["control"] == ctl)["cells"]}


def test_agent_version_and_human_edit(proj):  # noqa: F811
    code, c = proj
    _put(c, code, KEY, "信息科技部\n审计部")
    _seed(code)
    m = _map(c, code)
    assert m["summary"]["edited"] == 0
    log = _cells(m, "LOG-1")
    assert log["审计部"]["agent_role"] == "" and log["审计部"]["edited"] is False
    r = c.post(U.format(code), json={"control": "LOG-1", "dept": "审计部", "role": "lead"})
    assert r.status_code == 200, r.text
    m = r.json()
    log = _cells(m, "LOG-1")
    assert log["审计部"]["role"] == "lead" and log["审计部"]["agent_role"] == "" and log["审计部"]["edited"] is True
    row = next(x for x in m["rows"] if x["control"] == "LOG-1")
    assert row["check"] == "few_depts"                  # 人改后实时检查按现在的格重算
    assert m["summary"]["edited"] == 1 and m["summary"]["gaps"] == 0
    c.post(U.format(code), json={"control": "LOG-1", "dept": "信息科技部", "role": "witness"})
    m = _map(c, code)                                   # 存在后端：重新取仍在
    assert m["summary"]["edited"] == 2
    assert next(x for x in m["rows"] if x["control"] == "LOG-1")["check"] == ""
    # 改回与 Agent 版本相同 = 恢复该格
    m = c.post(U.format(code), json={"control": "LOG-1", "dept": "信息科技部", "role": ""}).json()
    assert m["summary"]["edited"] == 1 and _cells(m, "LOG-1")["信息科技部"]["edited"] is False


def test_bad_input(proj):  # noqa: F811
    code, c = proj
    _put(c, code, KEY, "信息科技部\n审计部")
    _seed(code)
    assert c.post(U.format(code), json={"control": "LOG-1", "dept": "审计部", "role": "boss"}).status_code == 422
    assert c.post(U.format(code), json={"control": "LOG-1", "dept": "人力部", "role": "lead"}).status_code == 422
    assert c.post(U.format(code), json={"control": "NOPE", "dept": "审计部", "role": "lead"}).status_code == 404
    c.post(f"/api/projects/{code}/survey/prep/map/na", json={"control": "LOG-1", "reason": "客户本期无该场景"})
    assert c.post(U.format(code), json={"control": "LOG-1", "dept": "审计部", "role": "lead"}).status_code == 409


def test_restore_one_and_reset_all(proj):  # noqa: F811
    code, c = proj
    _put(c, code, KEY, "信息科技部\n审计部")
    _seed(code)
    c.post(U.format(code), json={"control": "LOG-1", "dept": "审计部", "role": "lead"})
    c.post(U.format(code), json={"control": "ORG-1", "dept": "审计部", "role": ""})
    assert _map(c, code)["summary"]["edited"] == 2
    r = c.post(U.format(code) + "/restore", json={"control": "LOG-1", "dept": "审计部"})
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["edited"] == 1 and _cells(r.json(), "LOG-1")["审计部"]["role"] == ""
    assert c.post(U.format(code) + "/restore", json={"control": "LOG-1", "dept": "审计部"}).status_code == 409
    c.post(U.format(code), json={"control": "PRC-1", "dept": "审计部", "role": "witness"})
    r = c.post(f"/api/projects/{code}/survey/prep/map/reset", json={})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["summary"]["edited"] == 0
    assert all(not x["edited"] and x["role"] == x["agent_role"] for row in m["rows"] for x in row["cells"])
    assert c.post(f"/api/projects/{code}/survey/prep/map/reset", json={}).status_code == 409
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        acts = [x.action for x in db.scalars(select(SurveyPrepChange).where(SurveyPrepChange.project_id == pid)
                                             .order_by(SurveyPrepChange.id))]
        assert acts == ["cell", "cell", "cell_undo", "cell", "cell_reset"]
        assert all(x.candidate == "none" for x in db.scalars(select(SurveyPrepChange).where(
            SurveyPrepChange.project_id == pid)))
        ops = [a.detail for a in db.scalars(select(AuditLog).where(AuditLog.action == "survey.prep",
                                                                  AuditLog.project_code == code))]
        assert any('"op": "map_cell"' in d for d in ops) and any('"op": "map_reset"' in d for d in ops)


def test_non_member_404(proj):  # noqa: F811
    code, _ = proj
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.post(U.format(code), json={"control": "LOG-1", "dept": "审计部", "role": "lead"}).status_code == 404
    assert other.post(U.format(code) + "/restore", json={"control": "LOG-1", "dept": "审计部"}).status_code == 404
    assert other.post(f"/api/projects/{code}/survey/prep/map/reset", json={}).status_code == 404
    other.__exit__(None, None, None)
