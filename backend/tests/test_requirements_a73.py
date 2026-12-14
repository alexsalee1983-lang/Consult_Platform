"""五期 A73：需求页后端——变更单落库与项目经理确认、决定记录（签署与项目经理确认）、修订指令四路汇总。

虚拟客户数据；项目用 test_deliverables._new_project 现建。
"""
from datetime import timedelta

from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import AuditLog, ChangeOrder, Confirmation, Customization, Deliverable, DeliverableSection, Project, SignOff, User
from app.project import confirmations, contract_checks, landing, loops, requirements

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project

REQ_PLAIN = "D6 加一份值班手册"
REQ_MONEY = "追加费用做一次 D7 路线图复核"


def _clients():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm_user = create_user(("consultant",), {code: "manager"})
    pm = logged_in_client(app, pm_user)
    pm.username = pm_user[0]
    return code, member, pm


def _draft(c, code: str, *texts: str) -> list[dict]:
    """会上勾选新需求起草变更单（老 /contract/answers 接口已下线，直接调服务层，权限与回填规则不变）。"""
    reqs = [{"text": t, "deliverables": [t.split()[0] if t.startswith("D") else "D7"], "in_contract": False}
            for t in texts]
    me = c.get("/api/auth/me").json()["username"]
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == me))
        p = db.scalar(select(Project).where(Project.code == code))
        return contract_checks.answer(db, user, p, [], reqs, [])["change_orders"]


def test_answers_persist_change_orders_and_list():
    code, member, _ = _clients()
    orders = _draft(member, code, REQ_PLAIN)
    assert orders[0]["id"] and orders[0]["status"] == "draft"
    _draft(member, code, REQ_PLAIN)                                   # 同一条未处理的不重复落库
    r = member.get(f"/api/projects/{code}/change-orders")
    assert r.status_code == 200
    [row] = r.json()["items"]
    assert row["request"] == REQ_PLAIN and row["affects"] == ["D6"] and row["status"] == "draft"
    assert row["source"] == "会上勾选" and row["status_name"]


def test_pm_confirms_plain_change_order_into_customization():
    code, member, pm = _clients()
    [o] = _draft(member, code, REQ_PLAIN)
    url = f"/api/projects/{code}/change-orders/{o['id']}/decide"
    assert member.post(url, json={"decision": "confirm"}).status_code == 403          # 只有项目经理能确认
    assert pm.post(f"/api/projects/{code}/change-orders/999999/decide", json={"decision": "confirm"}).status_code == 404
    r = pm.post(url, json={"decision": "confirm"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "effective" and body["customization_id"]
    with SessionLocal() as db:
        item = db.get(Customization, body["customization_id"])
        assert item.source == "change" and item.status == "active" and item.text == REQ_PLAIN
        a = db.scalars(select(AuditLog).where(AuditLog.action == "change_order.decide", AuditLog.result == "allowed",
                                              AuditLog.project_code == code)).one()
        assert "值班手册" not in (a.detail or "")
    assert pm.post(url, json={"decision": "reject"}).status_code == 409                # 已生效的不能再改
    lst = member.get(f"/api/projects/{code}/customizations").json()
    assert any(i["source"] == "change" for i in lst["items"])


def test_commercial_change_order_waits_for_agreement():
    code, member, pm = _clients()
    [o] = _draft(member, code, REQ_MONEY)
    assert o["commercial"] is True
    url = f"/api/projects/{code}/change-orders/{o['id']}/decide"
    assert pm.post(url, json={"decision": "agreement_signed"}).status_code == 409    # 先确认，再登记补充协议
    r = pm.post(url, json={"decision": "confirm"}).json()
    assert r["status"] == "agreement" and r["customization_id"] is None
    r = pm.post(url, json={"decision": "agreement_signed"}).json()
    assert r["status"] == "effective" and r["customization_id"]


def test_reject_needs_no_text_but_guards_comment():
    code, member, pm = _clients()
    [o, o2] = _draft(member, code, REQ_PLAIN, REQ_MONEY)
    url = f"/api/projects/{code}/change-orders/{o['id']}/decide"
    bad = pm.post(url, json={"decision": "reject", "comment": "口令是 P@ssw0rd!2026 请勿外传"})
    assert bad.status_code == 422
    r = pm.post(url, json={"decision": "reject", "comment": "合同外，下期再议"}).json()
    assert r["status"] == "rejected" and r["comment"] == "合同外，下期再议"
    assert pm.post(f"/api/projects/{code}/change-orders/{o2['id']}/decide",
                   json={"decision": "bogus"}).status_code == 422


def _seed_history(code: str, pm_name: str) -> None:
    """直接写库造签署、退回、客户意见、对话改稿建议、上游变更与确认卡。"""
    now = utcnow()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d1, d4 = (db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == c))
                  for c in ("D1", "D4"))
        db.add(SignOff(project_id=p.id, deliverable_id=d1.id, action="sign", revision=2, versions={}, actor=pm_name,
                       created_at=now - timedelta(hours=5)))
        db.add(SignOff(project_id=p.id, deliverable_id=d4.id, action="return", revision=3, versions={},
                       comment="第 2 章整改优先级与 D3 结论不一致", actor=pm_name, created_at=now - timedelta(hours=4)))
        db.add(Confirmation(project_id=p.id, kind=confirmations.FEEDBACK_KIND, title="客户意见 · D4 第 1 章",
                            agent="客户意见回路", reason="客户希望表格加编号列", deliverable_code="D4", section_seq=1,
                            created_by=pm_name))
        db.add(Confirmation(project_id=p.id, kind=landing.SUGGEST_KIND, title="对话改稿建议 · D4 第 2 章",
                            agent="顾问对话", reason="第 2 章补一句值班交接要求", deliverable_code="D4", section_seq=2,
                            created_by=pm_name))
        db.add(Confirmation(project_id=p.id, kind="范围确认", title="是否纳入分支机构", agent="交付项目经理 Agent",
                            status="resolved", choice="B", resolution="选 B：只做总部", resolved_by=pm_name,
                            resolved_at=now - timedelta(hours=1), created_by=pm_name))
        db.add(DeliverableSection(deliverable_id=d4.id, seq=3, title="整改路线", current_version=2, created_by=pm_name,
                                  stale_reason="定制项变更", stale_at=now - timedelta(hours=2)))
        db.commit()


def test_decisions_include_signoffs_cards_and_change_orders():
    code, member, pm = _clients()
    _seed_history(code, pm.username)
    [o] = _draft(member, code, REQ_PLAIN)
    pm.post(f"/api/projects/{code}/change-orders/{o['id']}/decide", json={"decision": "confirm"})
    with SessionLocal() as db:      # A193：GET …/decisions 前端无调用已删，服务层仍供 A78 澄清回填
        items = requirements.decisions(db, db.scalar(select(Project).where(Project.code == code)))
    sources = {i["source"] for i in items}
    assert {"sign", "card", "change_order"} <= sources
    sign = next(i for i in items if i["source"] == "sign")
    assert sign["deliverable"] == "D1" and sign["by_manager"] is True
    co = next(i for i in items if i["source"] == "change_order")
    assert co["by_manager"] is True and "确认" in co["result"]
    card = next(i for i in items if i["source"] == "card" and i["title"] == "是否纳入分支机构")
    assert card["result"] == "选 B：只做总部" and card["by_manager"] is True
    assert items == sorted(items, key=lambda i: i["decided_at"], reverse=True)


def test_revision_instructions_four_routes():
    code, member, pm = _clients()
    pm_name = pm.username
    _seed_history(code, pm_name)
    r = member.get(f"/api/projects/{code}/revision-instructions")
    assert r.status_code == 200, r.text
    body = r.json()
    by = {i["route"]: i for i in body["items"]}
    assert set(by) == {"return", "feedback", "upstream", "chat"}
    assert by["return"]["deliverable"] == "D4" and by["return"]["open"] is True
    assert by["feedback"]["section"] == 1 and by["feedback"]["text"] == "客户希望表格加编号列"
    assert by["upstream"]["section"] == 3 and by["upstream"]["text"] == "定制项变更"
    assert by["chat"]["section"] == 2
    assert body["counts"] == {"return": 1, "feedback": 1, "upstream": 1, "chat": 1} and body["open"] == 4
    assert all(i["route_name"] for i in body["items"])
    # 退回后重新提交即关闭
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d4 = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == "D4"))
        db.add(SignOff(project_id=p.id, deliverable_id=d4.id, action="submit", revision=4, versions={}, actor=pm_name))
        db.commit()
    body = member.get(f"/api/projects/{code}/revision-instructions").json()
    assert next(i for i in body["items"] if i["route"] == "return")["open"] is False and body["open"] == 3


def test_change_orders_deleted_with_project():
    from app.project import deletion
    code, member, pm = _clients()
    [o] = _draft(member, code, REQ_PLAIN)
    pm.post(f"/api/projects/{code}/change-orders/{o['id']}/decide", json={"decision": "confirm"})
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        counts = deletion.purge(db, p)
        db.commit()
        assert counts["change_orders"] == 1
        assert not db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == p.id)).all()


def test_errata_card_joins_revision_instructions_as_upstream():
    """勘误卡进修订指令汇总：按“上游变更”归类，带来源卡编号；处理后关闭。"""
    code, member, pm = _clients()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        card = Confirmation(project_id=p.id, kind=loops.ERRATA, title="D4 引用的知识条目已下线，需判断是否勘误",
                            agent="平台", reason="D4 v2 已签署，引用的条目已下线：第 2 章：KB-1。",
                            deliverable_code="D4", subject="deliverable:D4", created_by=pm.username)
        db.add(card)
        db.commit()
        cid = card.id
    body = member.get(f"/api/projects/{code}/revision-instructions").json()
    [it] = [i for i in body["items"] if i["ref"] == f"confirmation:{cid}"]
    assert it["route"] == "upstream" and it["route_name"] == "上游变更"
    assert it["source_card"] == cid and it["deliverable"] == "D4" and it["open"] is True
    assert body["counts"]["upstream"] == 1 and body["open"] == 1
    with SessionLocal() as db:
        c = db.get(Confirmation, cid)
        c.status, c.choice, c.resolution, c.resolved_by = "resolved", "A", "选 A：发起勘误", pm.username
        db.commit()
    body = member.get(f"/api/projects/{code}/revision-instructions").json()
    [it] = [i for i in body["items"] if i["ref"] == f"confirmation:{cid}"]
    assert it["open"] is False and it["result"] == "选 A：发起勘误" and body["open"] == 0


def test_closeout_counts_open_change_orders_and_revisions():
    """结项核对：未处理的变更单、未落实的修订指令未清不能结项，给出清单。"""
    code, member, pm = _clients()
    [o] = _draft(member, code, REQ_MONEY)
    _seed_history(code, pm.username)
    cl = member.get(f"/api/projects/{code}/closeout").json()
    assert [x["id"] for x in cl["open_change_orders"]] == [o["id"]]
    assert cl["open_change_orders"][0]["status_name"] == "待项目经理确认"
    routes = sorted(x["route"] for x in cl["open_revisions"])
    assert routes == ["chat", "feedback", "return", "upstream"]
    assert all(x["open"] for x in cl["open_revisions"]) and cl["ready"] is False
    pm.post(f"/api/projects/{code}/change-orders/{o['id']}/decide", json={"decision": "confirm"})
    cl = member.get(f"/api/projects/{code}/closeout").json()
    assert cl["open_change_orders"][0]["status"] == "agreement"     # 待补充协议仍算未处理
    pm.post(f"/api/projects/{code}/change-orders/{o['id']}/decide", json={"decision": "agreement_signed"})
    assert member.get(f"/api/projects/{code}/closeout").json()["open_change_orders"] == []
