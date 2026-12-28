"""六期 #2323：总成附录 F.10 驾驶舱 / 现场调研 › 回收 / 严格保护五步 验收用例的追溯补测（后端条件）。虚拟客户数据，项目现建。"""
import secrets

import pytest
from app.core.db import SessionLocal
from app.main import app
from app.models import Project

from .conftest import create_user, logged_in_client
from .test_onsite_research_1585 import _base, _note, _session, _wrap
from .test_onsite_research_1585 import proj  # noqa: F401


def test_ac_collect_10_ring_and_ledger_same_rows(proj):  # noqa: F811
    """AC-p59-onsite-collect-10：场次已收尾、台账有该场应收 → 场次角标“应收 N”= 台账来源 = 本场的行数；回收环与到货曲线同口径（台账行号唯一编号源，2.12 ③）。"""
    code, lead, _, _, lu, _ = proj
    s = _session(lead, code, lead=lu)
    _note(lead, code, s["id"], "lead", lead_name="应急预案.docx", checkpoint="CP-1")
    _note(lead, code, s["id"], "lead", lead_name="值班记录表.xlsx", checkpoint="CP-2")
    _wrap(lead, code, s["id"])
    badge = next(x for x in lead.get(f"{_base(code)}/sessions").json()["sessions"] if x["id"] == s["id"])["receivables"]
    items = lead.get(f"/api/projects/{code}/materials").json()["items"]
    mine = [x for x in items if x.get("source") == f"S-{s['seq']:02d}"]
    assert badge == len(mine) == 2
    sm = lead.get(f"/api/projects/{code}/collect/summary").json()
    ring = next(r for r in sm["rings"] if r["key"] == "materials")
    assert ring["total"] == sm["arrival"]["all"]["total"] == len(items)   # 回收环、到货曲线与台账行数同一份


def test_ac_collect_06_gate_has_six_conditions_computed_by_backend(proj):  # noqa: F811
    """AC-p59-onsite-collect-06：回收完成关口六条（含取证覆盖率）逐条给 ok / 差什么 / 去处；未满足条带去处（“去处理 →”），条件由后端实算。"""
    code, lead, *_ = proj
    g = lead.get(f"/api/projects/{code}/collect/summary").json()["gate"]
    assert [c["key"] for c in g["conditions"]] == ["materials", "survey", "sessions", "asks", "conflicts", "coverage"]
    assert g["ok"] == all(c["ok"] for c in g["conditions"])
    for c in g["conditions"]:
        assert isinstance(c["ok"], bool) and c["label"]
        if not c["ok"]:
            assert c["missing"] and c["go"]   # 差什么 + 去处理


@pytest.fixture()
def grid():
    code = f"GRID-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        db.add(Project(code=code, service="SOC 运营体系设计", industry="电力", tier="strict"))
        db.commit()
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    yield code, outsider
    outsider.__exit__(None, None, None)


@pytest.mark.parametrize("path", ["consents", "summary-cards"])
def test_ac_strict_11_non_member_404_without_project_name(grid, path):
    """AC-strict-11：非项目成员访问严格保护取数接口（同意、摘要卡）→ 404，不出项目名。"""
    code, outsider = grid
    r = outsider.get(f"/api/projects/{code}/{path}")
    assert r.status_code == 404
    assert code not in r.text and "SOC 运营体系设计" not in r.text
