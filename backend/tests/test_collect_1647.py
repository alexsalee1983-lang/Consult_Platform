"""六期 A238 续（#1647）：回收页签 关口六条“去处理 →”、累积到货曲线（计划 / 实际 / 逾期，按部门）、驻场日报后端下线。

虚拟客户数据；项目用 test_deliverables._new_project 现建。
"""
from datetime import date

import pytest

from app.main import app
from app.project import collect_summary

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def proj():
    code = _new_project()
    c = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    yield code, c
    c.__exit__(None, None, None)


def test_arrival_plan_actual_overdue_by_dept():
    d = date.fromisoformat
    rows = [{"dept": "信息科技部", "due": d("2026-12-10"), "got": d("2026-12-09"), "overdue": False},
            {"dept": "信息科技部", "due": d("2026-12-12"), "got": None, "overdue": True},
            {"dept": "风险管理部", "due": d("2026-12-12"), "got": d("2026-12-15"), "overdue": False},
            {"dept": "风险管理部", "due": None, "got": None, "overdue": False}]
    a = collect_summary.arrival(rows, d("2026-12-19"))
    assert a["today"] == "2026-12-19" and a["depts"] == ["信息科技部", "风险管理部"]
    al = a["all"]
    assert (al["total"], al["got"], al["overdue"]) == (4, 2, 1)
    assert al["plan"] == [{"day": "2026-12-10", "n": 1}, {"day": "2026-12-12", "n": 3}]
    assert al["actual"] == [{"day": "2026-12-09", "n": 1}, {"day": "2026-12-15", "n": 2}]
    it = a["by_dept"]["信息科技部"]
    assert (it["total"], it["got"], it["overdue"]) == (2, 1, 1)
    assert it["plan"][-1]["n"] == 2 and it["actual"] == [{"day": "2026-12-09", "n": 1}]
    assert collect_summary.arrival([], d("2026-12-19"))["all"] == {"total": 0, "got": 0, "overdue": 0, "plan": [], "actual": []}


def test_summary_has_arrival_and_gate_go(proj):
    code, c = proj
    body = c.get(f"/api/projects/{code}/collect/summary").json()
    a = body["arrival"]
    assert set(a) == {"today", "depts", "all", "by_dept"}
    assert a["all"]["total"] == body["rings"][0]["total"]                 # 与资料台账同一口径
    go = {x["key"]: x["go"] for x in body["gate"]["conditions"]}
    assert go == collect_summary.GO and all(v.startswith(("n2-run?", "n2-prep?")) for v in go.values())


def test_onsite_daily_endpoints_removed(proj):
    code, c = proj
    assert c.get(f"/api/projects/{code}/onsite/daily").status_code == 404
    assert c.post(f"/api/projects/{code}/onsite/daily/push", json={}).status_code in (404, 405)
    tasks = c.get("/api/my-tasks").json()["tasks"]
    assert not [t for t in tasks if t["kind"] == "daily_report"]
