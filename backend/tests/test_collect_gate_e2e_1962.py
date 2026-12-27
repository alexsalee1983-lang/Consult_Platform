"""issue 1962：e2e 全链段 3 口径——新立项目（没开调研场次、没发问卷）回收完成关口只差“资料收齐”；
逐项登记把必需资料标“已收未传”后六条全满足、项目经理可放行。虚拟客户数据。"""
import pytest

from app.main import app

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def proj():
    code = _new_project()
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    yield code, pm
    pm.__exit__(None, None, None)


def test_fresh_project_gate_only_materials_then_release(proj):
    code, pm = proj
    g = pm.get(f"/api/projects/{code}/collect/summary").json()["gate"]
    assert [c["key"] for c in g["conditions"] if not c["ok"]] == ["materials"], g["conditions"]
    items = pm.get(f"/api/projects/{code}/materials").json()["items"]
    assert any(i["required"] for i in items)
    for i in items:
        if i["required"]:
            r = pm.put(f"/api/projects/{code}/materials/{i['code']}", json={"status": "offline", "note": "", "evidence_code": ""})
            assert r.status_code == 200, r.text
    g = pm.get(f"/api/projects/{code}/collect/summary").json()["gate"]
    assert g["ok"] and "release" in g["allowed_actions"], g["conditions"]
    assert pm.post(f"/api/projects/{code}/collect/release").status_code == 200
