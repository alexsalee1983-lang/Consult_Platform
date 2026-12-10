"""六期 #1146：结项汇报会（closing）、月度例会（monthly）复用 A103 会议回流（会议模式 → 纪要 → 回收 → 意见）。

虚拟客户数据，项目用 test_deliverables._new_project 现建。
"""
import pytest

from app.main import app
from app.project import meetings as mt

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_meetings_a103 import _mark, _mark_rest


@pytest.fixture()
def proj():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    return code, member, pm


def _open(c, code: str, kind: str) -> dict:
    r = c.post(f"/api/projects/{code}/meetings", json={"kind": kind})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("kind,name", [("closing", "结项汇报会"), ("monthly", "月度例会")])
def test_closing_and_monthly_open_with_own_agenda(proj, kind, name):
    code, member, _ = proj
    m = _open(member, code, kind)
    assert m["kind_name"] == name and m["items"]
    assert [i["key"] for i in m["items"]] == [s.key for s in mt.CATALOG[kind]]
    assert _open(member, code, kind)["id"] == m["id"]          # 同类未确认的不重复建
    assert _open(member, code, "kickoff")["id"] != m["id"]     # 与启动会各开各的


def test_closing_extra_request_becomes_change_order_with_closing_source(proj):
    code, member, pm = proj
    m = _open(member, code, "closing")
    _mark(member, code, m, "extra_requests", "change", "希望增加一次制度宣贯")
    _mark(member, code, m, "next_steps", "pending")
    _mark_rest(member, code, m)
    assert pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 200
    orders = member.get(f"/api/projects/{code}/change-orders").json()["items"]
    assert [(o["request"], o["source"]) for o in orders] == [("希望增加一次制度宣贯", "结项汇报回流")]
    issues = member.get(f"/api/projects/{code}/meeting-events", params={"target": "issues"}).json()["items"]
    assert [e["key"] for e in issues] == ["next_steps"]


def test_monthly_items_refresh_plan_and_collection(proj):
    code, member, pm = proj
    m = _open(member, code, "monthly")
    _mark_rest(member, code, m)
    pv = member.get(f"/api/projects/{code}/meetings/{m['id']}/preview").json()["effects"]
    targets = {e["target"] for e in pv if e["kind"] == "event"}
    assert {"plan", "collection"} <= targets
    assert member.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 403   # 只有项目经理能确认
    assert pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 200


def test_unknown_kind_lists_all_catalog_names(proj):
    code, member, _ = proj
    r = member.post(f"/api/projects/{code}/meetings", json={"kind": "nope"})
    assert r.status_code == 422 and "结项汇报会" in r.text and "月度例会" in r.text
