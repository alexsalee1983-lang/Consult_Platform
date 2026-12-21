"""六期 #1872：总成附录 F.10 续第五批（交付管理、交付设置与团队）验收用例的后端条件转 pytest。

只补已有测试没覆盖的 AC；已覆盖的见 PR 描述对照表。虚拟客户数据，项目现建。
"""
from app.main import app

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


def test_ac_docs_05_and_settings_05_non_member_404():
    """AC-docs-05、AC-settings-05：非项目成员访问交付管理四页签与交付设置三页签的取数、写接口一律 404，不出项目名。"""
    code = _new_project()
    pm_user = create_user(("consultant",), {code: "manager"})
    out = logged_in_client(app, create_user(("consultant",), {}))
    try:
        p = f"/api/projects/{code}"
        for r in (out.get(p), out.get(f"{p}/outputs"), out.get(f"{p}/materials"), out.get(f"{p}/pm"),
                  out.get(f"{p}/plan/versions"), out.get(f"{p}/client-schedule"),
                  out.get(f"{p}/change-orders"), out.post(f"{p}/change-orders", json={"request": "加一次培训（虚拟）", "kind": "extra", "origin": "方案取舍",
                                                       "duration_days": 1, "commercial": True, "affects": ["D1"]}),
                  out.get(f"{p}/client-requests"),
                  out.get(f"{p}/members"), out.put(f"{p}/members/{pm_user[0]}", json={"project_role": "member"}),
                  out.delete(f"{p}/members/{pm_user[0]}"),
                  out.get(f"{p}/team"), out.get(f"{p}/handovers"),
                  out.post(f"{p}/handovers", json={"from_user": pm_user[0], "to_user": pm_user[0]}),
                  out.get(f"{p}/field-matrix"), out.get(f"{p}/key-persons"),
                  out.get(f"{p}/customizations"), out.get(f"{p}/client-files")):
            assert r.status_code == 404, (r.request.method, r.request.url, r.status_code)
            assert code not in r.text
    finally:
        out.__exit__(None, None, None)


def test_ac_settings_06_member_cannot_maintain_team():
    """AC-settings-06：项目成员（非项目经理）只读——增删成员、发起转交都被拒，成员表不变。"""
    code = _new_project()
    pm_user = create_user(("consultant",), {code: "manager"})
    mu = create_user(("consultant",), {code: "member"})
    other = create_user(("consultant",), {})
    member = logged_in_client(app, mu)
    try:
        p = f"/api/projects/{code}"
        before = member.get(f"{p}/members").json()
        assert member.put(f"{p}/members/{other[0]}", json={"project_role": "member"}).status_code == 403
        assert member.delete(f"{p}/members/{pm_user[0]}").status_code == 403
        assert member.post(f"{p}/handovers", json={"from_user": mu[0], "to_user": pm_user[0]}).status_code == 403
        assert member.get(f"{p}/members").json() == before
    finally:
        member.__exit__(None, None, None)
