"""六期 F1（issue #960）：对象带 allowed_actions / blocked_reason，与接口实际校验同一个函数。

约定：allowed_actions 含某动作 ⇔ 对应接口 200；不含（角色不够）⇔ 403，且 blocked_reason 给出中文原因。
顾问只浏览项目（各 GET 接口）不再产生 result=denied 审计；非成员仍 404，不泄露对象。虚拟客户数据。
"""

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT, PROJECT_LEAD
from app.main import app
from app.models import AuditLog, Project
from app.services import storage

from .conftest import create_user, logged_in_client
from .test_a26_deliv import model, team  # noqa: F401  fixture
from .test_a76_gate_sign import G, _d5_acked, _ready
from .test_client_ack import store  # noqa: F401  fixture
from .test_deletion import REF, _ok, _project
from .test_deliverables import _new_project
from .test_meetings_a103 import _mark_rest, _open
from .test_requirements_a73 import REQ_MONEY, REQ_PLAIN, _draft


def _check(obj: dict, action: str, resp) -> None:
    """allowed_actions 含动作 ⇔ 200；不含 ⇔ 403 且带原因。"""
    if action in obj["allowed_actions"]:
        assert resp.status_code == 200, resp.text
    else:
        assert obj["blocked_reason"], obj
        assert resp.status_code == 403, resp.text


@pytest.fixture()
def proj():
    code = _new_project()
    users = [create_user((CONSULTANT,), {code: "member"}), create_user((CONSULTANT,), {code: "manager"}),
             create_user((CONSULTANT,), {"MFG-C": "member"})]
    clients = [logged_in_client(app, u) for u in users]
    yield code, *clients
    for c in clients:
        c.__exit__(None, None, None)


def _denied(code: str) -> int:
    with SessionLocal() as db:
        return len(db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                     AuditLog.result == "denied")).all())


@pytest.mark.parametrize("who", ["member", "manager"])
def test_change_order_actions_match_decide(proj, who):
    code, member, pm, _ = proj
    _draft(member, code, REQ_PLAIN)
    c = member if who == "member" else pm
    [o] = c.get(f"/api/projects/{code}/change-orders").json()["items"]
    if who == "member":
        assert o["allowed_actions"] == [] and "项目经理" in o["blocked_reason"]
    else:
        assert set(o["allowed_actions"]) == {"confirm", "clarify", "adjust", "formal", "reject"} and o["blocked_reason"] == ""
    _check(o, "confirm", c.post(f"/api/projects/{code}/change-orders/{o['id']}/decide", json={"decision": "confirm"}))


def test_change_order_actions_follow_status(proj):
    code, member, pm, _ = proj
    [o] = _draft(member, code, REQ_MONEY)
    r = pm.post(f"/api/projects/{code}/change-orders/{o['id']}/decide", json={"decision": "confirm"}).json()
    assert r["status"] == "agreement" and set(r["allowed_actions"]) == {"agreement_signed", "reject"}
    r = pm.post(f"/api/projects/{code}/change-orders/{o['id']}/decide", json={"decision": "agreement_signed"}).json()
    assert r["status"] == "effective" and r["allowed_actions"] == []


@pytest.mark.parametrize("who", ["member", "manager"])
def test_meeting_confirm_actions(proj, who):
    code, member, pm, _ = proj
    m = _open(member, code)
    _mark_rest(member, code, m)
    c = member if who == "member" else pm
    got = c.get(f"/api/projects/{code}/meetings/{m['id']}").json()
    assert ("confirm" in got["allowed_actions"]) is (who == "manager")
    assert [x["allowed_actions"] for x in c.get(f"/api/projects/{code}/meetings").json()["items"]] == \
        [got["allowed_actions"]]
    _check(got, "confirm", c.post(f"/api/projects/{code}/meetings/{m['id']}/confirm"))
    if who == "manager":
        assert c.get(f"/api/projects/{code}/meetings/{m['id']}").json()["allowed_actions"] == []   # 已确认


def _pm_card(member, code: str) -> int:
    base = f"/api/projects/{code}/customizations"
    item = member.post(base, json={"source": "chat", "text": "D4 增加《外包管理》一章"}).json()["items"][0]
    assert member.post(f"/api/confirmations/{item['card_id']}/resolve", json={"choice": "A"}).status_code == 200
    item = next(i for i in member.get(base).json()["items"] if i["id"] == item["id"])
    assert item["status"] == "pending_pm"
    return item["card_id"]


@pytest.mark.parametrize("who", ["member", "manager"])
def test_manager_card_owner(proj, who):
    code, member, pm, _ = proj
    cid = _pm_card(member, code)
    c = member if who == "member" else pm
    detail = c.get(f"/api/projects/{code}").json()
    card = next(x for x in detail["confirmations"] if x["id"] == cid)
    listed = next(x for x in c.get("/api/confirmations").json() if x["id"] == cid)
    assert card["allowed_actions"] == listed["allowed_actions"]
    if who == "member":
        assert card["allowed_actions"] == [] and "项目经理" in card["blocked_reason"]
        tasks = c.get("/api/my-tasks").json()
        refs = [t.get("ref_id") for t in tasks.get("tasks", tasks.get("items", []))] if isinstance(tasks, dict) else []
        assert cid not in refs                                          # 定制项审批卡不进顾问待办
    _check(card, "resolve", c.post(f"/api/confirmations/{cid}/resolve", json={"choice": "A"}))


def test_project_manage_action_and_nonmember_404(proj):
    code, member, pm, outsider = proj
    assert pm.get(f"/api/projects/{code}").json()["allowed_actions"] == ["manage"]
    d = member.get(f"/api/projects/{code}").json()
    assert d["allowed_actions"] == [] and "项目经理" in d["blocked_reason"]
    for url in (f"/api/projects/{code}", f"/api/projects/{code}/change-orders", f"/api/projects/{code}/meetings"):
        assert outsider.get(url).status_code == 404                     # 红线 6：不泄露对象是否存在


def test_consultant_browsing_leaves_no_denied_audit(proj):
    code, member, _, _ = proj
    _draft(member, code, REQ_PLAIN)
    m = _open(member, code)
    _pm_card(member, code)
    for url in (f"/api/projects/{code}", f"/api/projects/{code}/change-orders", f"/api/projects/{code}/meetings",
                f"/api/projects/{code}/meetings/{m['id']}", f"/api/projects/{code}/confirmations",
                f"/api/projects/{code}/customizations", f"/api/projects/{code}/gates/sign", "/api/confirmations"):
        assert member.get(url).status_code == 200, url
    assert _denied(code) == 0


def test_deletion_requester_sees_blocked(monkeypatch):
    monkeypatch.setattr(storage, "enabled", lambda: False)
    both, lead2 = create_user((CONSULTANT, PROJECT_LEAD)), create_user((PROJECT_LEAD,))
    code = _project(both[0])
    c, ld = logged_in_client(app, both), logged_in_client(app, lead2)
    try:
        d = c.post(f"/api/projects/{code}/deletions",
                   json={"request_ref": REF, "received_on": clock.today().isoformat()}).json()
        mine = c.get(f"/api/deletions/{d['id']}").json()
        assert mine["allowed_actions"] == [] and "发起人" in mine["blocked_reason"]
        assert next(x for x in c.get("/api/deletions").json() if x["id"] == d["id"])["allowed_actions"] == []
        _check(mine, "confirm", c.post(f"/api/deletions/{d['id']}/confirm", json={"flowback": "none", **_ok(code)}))
        other = ld.get(f"/api/deletions/{d['id']}").json()
        assert other["allowed_actions"] == ["confirm"]
        _check(other, "confirm", ld.post(f"/api/deletions/{d['id']}/confirm", json={"flowback": "none", **_ok(code)}))
    finally:
        c.__exit__(None, None, None)
        ld.__exit__(None, None, None)


def test_early_start_self_approve_blocked():
    code = _new_project()
    with SessionLocal() as db:
        db.scalar(select(Project).where(Project.code == code)).early_start_on = clock.today()
        db.commit()
    mgr = logged_in_client(app, create_user((PROJECT_LEAD,), {code: "manager"}))
    other = logged_in_client(app, create_user((PROJECT_LEAD,)))
    try:
        mine = next(x for x in mgr.get("/api/early-starts").json() if x["code"] == code)
        assert mine["allowed_actions"] == [] and "另一位负责人" in mine["blocked_reason"]
        _check(mine, "approve", mgr.post(f"/api/projects/{code}/early-start/approve"))
        theirs = next(x for x in other.get("/api/early-starts").json() if x["code"] == code)
        assert theirs["allowed_actions"] == ["approve"]
        _check(theirs, "approve", other.post(f"/api/projects/{code}/early-start/approve"))
    finally:
        mgr.__exit__(None, None, None)
        other.__exit__(None, None, None)


@pytest.mark.usefixtures("no_kb_slots")
def test_gate_sign_actions(team, model, store):  # noqa: F811
    code, _, member, mgr_a, _ = team
    _ready(member, code)
    _d5_acked(mgr_a, code)
    st = member.get(f"/api/projects/{code}/{G}").json()
    assert st["allowed_actions"] == [] and st["blocked_reason"]
    _check(st, "sign", member.post(f"/api/projects/{code}/{G}", json={}))
    st = mgr_a.get(f"/api/projects/{code}/{G}").json()
    assert st["allowed_actions"] == ["sign"]
    _check(st, "sign", mgr_a.post(f"/api/projects/{code}/{G}", json={}))
