"""六期 A103：客户会议回流通用件，先落 ④ 启动会回流（A～G 七类逐项确认 → 刷新下游）。

验收表（docs/项目交付整体框架.md 第十节）第 6、9、10、11 行；虚拟客户数据，项目用 test_deliverables._new_project 现建。
"""
import pytest
from sqlalchemy import select

from app.agents import call
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ChangeOrder, Deliverable, DeliverableSection, Job, Meeting, MeetingEvent, Project
from app.project import meetings as mt
from app.services import gateway, jobs, storage

from .conftest import create_user, logged_in_client
from .test_contract_a40 import _card, _store
from .test_deliverables import _new_project


def _events(code: str, target: str = "") -> list[dict]:
    """#1204：GET meeting-events 已下线（事件由授权台账、项目管理横线消费），测试直接读服务。"""
    with SessionLocal() as db:
        return mt.events(db, db.scalar(select(Project).where(Project.code == code)), target)

SCOPE = "总行信息科技部及两家分行（虚拟）"


@pytest.fixture()
def proj():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    return code, member, pm


def _open(c, code: str) -> dict:
    r = c.post(f"/api/projects/{code}/meetings", json={"kind": "kickoff"})
    assert r.status_code == 200, r.text
    return r.json()


def _item(m: dict, key: str) -> dict:
    return next(i for i in m["items"] if i["key"] == key)


def _mark(c, code: str, m: dict, key: str, result: str, value: str = "") -> dict:
    r = c.post(f"/api/projects/{code}/meetings/{m['id']}/items/{_item(m, key)['id']}",
               json={"result": result, "value": value})
    assert r.status_code == 200, r.text
    return r.json()


def _mark_rest(c, code: str, m: dict) -> None:
    cur = c.get(f"/api/projects/{code}/meetings/{m['id']}").json()
    for i in cur["items"]:
        if not i["result"]:
            _mark(c, code, cur, i["key"], "confirm")


def _written(code: str, *dcodes: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        for d in db.scalars(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code.in_(dcodes))):
            db.add(DeliverableSection(deliverable_id=d.id, seq=1, title="第一章", current_version=1, created_by="t"))
        db.commit()


def _stale(code: str) -> set[str]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return {d.code for d in p.deliverables for s in d.sections if s.stale_reason}


# 验收第 6 行：A～G 清单逐项出现，建议值取已核对要点卡并带来源，没有来源的标“待补”
def test_kickoff_lists_a_to_g_with_card_suggestions(proj):
    code, member, _ = proj
    _store(code, _card(in_scope=SCOPE))
    m = _open(member, code)
    assert m["kind"] == "kickoff" and m["status"] == "open"
    assert {i["category"] for i in m["items"]} == set("ABCDEFG")
    assert len(m["items"]) == len(mt.CATALOG["kickoff"])
    org = _item(m, "scope_org")
    assert org["suggested"] == SCOPE and org["source"] == "合同要点卡"
    assert _item(m, "tier")["suggested"] == "标准保护" and _item(m, "tier")["source"] == "立项"
    blank = _item(m, "escalation")
    assert blank["suggested"] == "" and blank["source"] == mt.MISSING
    assert _open(member, code)["id"] == m["id"]                  # 同类会议未确认前不重复建
    assert member.get(f"/api/projects/{code}/meetings").json()["items"][0]["id"] == m["id"]


def test_mark_validates_and_guards(proj):
    code, member, _ = proj
    m = _open(member, code)
    url = f"/api/projects/{code}/meetings/{m['id']}/items/{_item(m, 'scope_org')['id']}"
    assert member.post(url, json={"result": "maybe"}).status_code == 422
    assert member.post(url, json={"result": "change", "value": ""}).status_code == 422      # 改为…必须写改后值
    bad = member.post(url, json={"result": "change", "value": "口令是 P@ssw0rd!2026 请勿外传"})
    assert bad.status_code == 422
    r = member.post(url, json={"result": "change", "value": SCOPE})
    assert r.status_code == 200 and r.json()["result"] == "change" and r.json()["value"] == SCOPE
    with SessionLocal() as db:
        for a in db.scalars(select(AuditLog).where(AuditLog.action.like("meeting.%"), AuditLog.project_code == code)):
            assert "分行" not in (a.detail or "") and "P@ss" not in (a.detail or "")


# 验收第 9 行：范围变化 → 下游交付件“需更新”；预览不落库
def test_scope_change_preview_then_marks_downstream(proj):
    code, member, pm = proj
    _written(code, "D2", "D3")
    m = _open(member, code)
    _mark(member, code, m, "scope_org", "change", SCOPE + "，新增一家子公司")
    _mark_rest(member, code, m)
    pv = member.get(f"/api/projects/{code}/meetings/{m['id']}/preview")
    assert pv.status_code == 200, pv.text
    stale = [e for e in pv.json()["effects"] if e["kind"] == "stale"]
    assert stale and "D2" in stale[0]["deliverables"]
    assert _stale(code) == set()                                  # 预览不落库
    with SessionLocal() as db:
        assert db.scalars(select(MeetingEvent).where(MeetingEvent.meeting_id == m["id"])).first() is None
    assert member.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 403   # 只有项目经理确认
    r = pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "confirmed"
    assert {"D2", "D3"} <= _stale(code)
    assert pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 409
    assert member.post(f"/api/projects/{code}/meetings/{m['id']}/items/{_item(m, 'scope_org')['id']}",
                       json={"result": "confirm"}).status_code == 409            # 确认后不能再改


def test_confirm_requires_every_item_marked(proj):
    code, member, pm = proj
    m = _open(member, code)
    _mark(member, code, m, "scope_org", "confirm")
    r = pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm")
    assert r.status_code == 409 and "没点选" in r.text


# 验收第 10 行：合同外需求 → 变更单候选；待定项 → 问题清单
def test_extra_request_becomes_change_order_and_pending_goes_to_issues(proj):
    code, member, pm = proj
    m = _open(member, code)
    _mark(member, code, m, "extra_requests", "change", "D6 加一份值班手册")
    _mark(member, code, m, "selfeval_by", "pending")
    _mark_rest(member, code, m)
    assert pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 200
    orders = member.get(f"/api/projects/{code}/change-orders").json()["items"]
    assert [(o["request"], o["source"], o["affects"]) for o in orders] == [("D6 加一份值班手册", mt.SOURCE, ["D6"])]
    issues = _events(code, "issues")
    from app.project.kickoff_pack import AFTER                   # issue 1342：基线默认会后的项开会即记待定，同进问题清单
    assert sorted(e["key"] for e in issues) == sorted({"selfeval_by", *AFTER})
    assert all(e["status"] == "open" for e in issues)
    targets = {e["target"] for e in _events(code)}
    assert member.get(f"/api/projects/{code}/meeting-events").status_code == 404   # #1204 已下线
    assert {"plan", "directory", "collection", "issues"} <= targets       # B/C/D 留给 A122、A108 消费


# 验收第 11 行：E 档位与签署人 → 授权台账（A104 消费刷新事件）
def test_tier_change_emits_auth_ledger_event(proj):
    code, member, pm = proj
    m = _open(member, code)
    _mark(member, code, m, "tier", "change", "严格档")
    _mark_rest(member, code, m)
    preview = member.get(f"/api/projects/{code}/meetings/{m['id']}/preview").json()["effects"]
    assert any(e["kind"] == "event" and e["target"] == "auth_ledger" for e in preview)
    assert pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 200
    ev = _events(code, "auth_ledger")
    assert {e["key"] for e in ev} >= {"tier"}
    assert next(e for e in ev if e["key"] == "tier")["value"] == "严格档"
    led = member.get(f"/api/projects/{code}/intake/authorizations").json()    # A104 台账视图带出会上改动
    upd = {u["key"]: u for u in led["meeting_updates"]}
    assert upd["tier"]["value"] == "严格档" and upd["tier"]["label"]


@pytest.fixture()
def fake_store(monkeypatch):
    objs: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, ct="": objs.__setitem__(f"{area}:{key}", data))
    monkeypatch.setattr(storage, "get", lambda area, key: objs[f"{area}:{key}"])
    monkeypatch.setattr(storage, "delete", lambda area, key: objs.pop(f"{area}:{key}", None))
    return objs


def test_minutes_prefill_marked_pending_review_until_verified(proj, fake_store, monkeypatch):
    code, member, pm = proj
    m = _open(member, code)
    org_id = _item(m, "scope_org")["id"]
    seen: list[str] = []

    def fake(db, agent, message, **kw):
        seen.append(message)
        assert agent == mt.AGENT and kw["project"] is not None
        out = {"items": [{"id": org_id, "result": "change", "value": SCOPE},
                         {"id": 999999, "result": "confirm"}]}                     # 不认识的编号忽略
        return call.Result(gateway.Completion(text="{}", model="m", demo=False), out, "v", "standard")
    monkeypatch.setattr(mt.call, "call", fake)
    minutes = "启动会纪要（虚拟）：范围调整为总行信息科技部及两家分行。"
    r = member.post(f"/api/projects/{code}/meetings/{m['id']}/minutes",
                    files={"file": ("纪要.md", minutes.encode(), "text/markdown")})
    assert r.status_code == 202, r.text
    with SessionLocal() as db:
        job = db.scalars(select(Job).where(Job.kind == mt.JOB_KIND, Job.project_code == code)).one()
        jobs.run(db, job)
    assert "两家分行" in seen[0]
    assert not any(k.endswith("input.json") for k in fake_store)          # 纪要正文不留存
    st = member.get(f"/api/projects/{code}/meetings/{m['id']}/minutes").json()
    assert st["status"] == "done"
    cur = member.get(f"/api/projects/{code}/meetings/{m['id']}").json()
    org = _item(cur, "scope_org")
    assert org["draft"] is True and org["result"] == "change" and org["value"] == SCOPE
    _mark_rest(member, code, cur)                                          # 只点没结果的项，Agent 预填仍待核对
    r = pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm")
    assert r.status_code == 409 and "待核对" in r.text
    _mark(member, code, cur, "scope_org", "change", SCOPE)                 # 人核对后才生效
    assert pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 200
    with SessionLocal() as db:
        for a in db.scalars(select(AuditLog).where(AuditLog.action.like("meeting.%"), AuditLog.project_code == code)):
            assert "分行" not in (a.detail or "")


def test_non_member_404_and_project_deletion_cleans_up(proj):
    code, member, _ = proj
    m = _open(member, code)
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{code}/meetings/{m['id']}").status_code == 404
    other_code = _new_project()
    mine = logged_in_client(app, create_user(("consultant",), {other_code: "member"}))
    assert mine.get(f"/api/projects/{other_code}/meetings/{m['id']}").status_code == 404   # 别的项目的会议
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert mt.delete_for_project(db, p.id) >= 1
        db.commit()
        assert db.scalars(select(Meeting).where(Meeting.project_id == p.id)).first() is None
        assert db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == p.id)).first() is None
