"""六期 #1797：总成附录 F.10 续（驾驶舱、调研准备）验收用例的后端条件转 pytest。

只补已有测试没覆盖的 AC；已覆盖的见 PR 描述对照表。虚拟客户数据，项目现建。
"""
from app.main import app

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_evidence_map_1514 import proj  # noqa: F401


def test_ac_home_05_and_prep_05_non_member_404():
    """AC-home-05、AC-p59-survey-prep-05：非项目成员访问驾驶舱首屏聚合与调研准备各页签取数接口一律 404，不暗示项目存在。"""
    code = _new_project()
    out = logged_in_client(app, create_user(("consultant",), {}))
    try:
        for url in ("", "/cockpit", "/sources", "/survey/questions", "/survey/packs", "/survey/facts"):
            r = out.get(f"/api/projects/{code}{url}")
            assert r.status_code == 404, url
            assert code not in r.text
    finally:
        out.__exit__(None, None, None)


def test_ac_prep_08_cell_audit_has_checkpoint_and_dept(proj):  # noqa: F811
    """AC-p59-survey-prep-08：点格子存后端、标人改；审计记检查点编号与部门码，不记原文。"""
    import json

    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.models import AuditLog

    from .test_evidence_map_1514 import KEY, _seed
    from .test_source_map_1529 import _put
    code, c = proj
    _put(c, code, KEY, "信息科技部\n审计部")
    _seed(code)
    r = c.post(f"/api/projects/{code}/survey/prep/map/cell", json={"control": "LOG-1", "dept": "审计部", "role": "lead"})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        rows = [json.loads(a.detail) for a in db.scalars(select(AuditLog).where(
            AuditLog.action == "survey.prep", AuditLog.project_code == code))]
    cell = [d for d in rows if d.get("op") == "map_cell"]
    assert cell and cell[-1]["control"] == "LOG-1" and cell[-1]["dept"] == "审计部"
