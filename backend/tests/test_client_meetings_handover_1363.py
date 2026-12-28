"""issue 1363 组 4（迁移 0100）：交付设置“客户会议”表（改日期、与某场合并、跳过、加一场会、恢复默认；
项目经理改、写一句理由，每次改动计划版本 +1 并标“需客户确认”；4 周以内小项目默认 3 场）和团队“转交”流程
（选交出人 / 接手人 → Agent 生成交接摘要草稿（可改）→ 确认转交：未处理待办、未签署交付件主写一并转给接手人）。

虚拟客户数据；项目用 test_requirements_a73._clients 现建。规则在 app/project/client_meetings.py、app/project/handover.py。
"""
from datetime import timedelta

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.models import AuditLog, Confirmation, Deliverable, PlanVersion, Project, User
from app.project import pm_line

from .conftest import create_user, logged_in_client
from .test_requirements_a73 import _clients, app


def _pid(code: str) -> int:
    with SessionLocal() as db:
        return db.scalars(select(Project.id).where(Project.code == code)).one()


def _items(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}/client-meetings")
    assert r.status_code == 200, r.text
    return r.json()


def _by_name(b: dict) -> dict:
    return {x["name"]: x for x in b["items"]}


def test_default_meetings_and_small_project_hint():
    code, member, _ = _clients()
    b = _items(member, code)
    names = [x["name"] for x in b["items"]]
    assert "启动会" in names and len(names) >= 3
    assert all(x["arrangement"] == "" for x in b["items"])
    assert b["hint"] == "4 周以内的小项目默认 3 场：启动、中期与评审合并、结项"
    assert b["can_edit"] is False
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.total_weeks = 4
        db.commit()
    b = _items(member, code)
    assert b["small_project"] is True
    live = [x for x in b["items"] if x["arrangement"] not in ("merged", "skipped")]
    assert len(live) == 3


def test_pm_edits_meetings_with_reason_and_plan_version():
    code, member, pm = _clients()
    names = _by_name(_items(pm, code))
    assert _items(pm, code)["can_edit"] is True
    target = next(n for n in names if n != "启动会")
    other = next(n for n in names if n not in ("启动会", target))
    url = f"/api/projects/{code}/client-meetings/{target}"
    # 只有项目经理能改；理由必填
    assert member.post(url, json={"action": "skip", "reason": "客户要求"}).status_code == 403
    assert pm.post(url, json={"action": "skip", "reason": ""}).status_code == 422
    # 改日期
    d = (clock.today() + timedelta(days=20)).isoformat()
    r = pm.post(url, json={"action": "date", "date": d, "reason": "客户领导出差，改期"})
    assert r.status_code == 200, r.text
    assert _by_name(r.json())[target]["date"] == d and _by_name(r.json())[target]["changed"] is True
    # 合并：不能并入自己，不能并入不存在的会
    assert pm.post(url, json={"action": "merge", "into": target, "reason": "合并"}).status_code == 422
    assert pm.post(url, json={"action": "merge", "into": "不存在的会", "reason": "合并"}).status_code == 422
    r = pm.post(url, json={"action": "merge", "into": other, "reason": "客户希望一次汇报"})
    m = _by_name(r.json())[target]
    assert m["arrangement"] == "merged" and m["merged_into"] == other and m["label"] == f"与{other}合并"
    # 跳过
    r = pm.post(url, json={"action": "skip", "reason": "客户不需要"})
    assert _by_name(r.json())[target]["arrangement"] == "skipped" and _by_name(r.json())[target]["label"] == "跳过"
    # 加一场会
    add = {"name": "专题研讨会", "date": d, "reason": "客户要求加开数据分类专题"}
    assert member.post(f"/api/projects/{code}/client-meetings", json=add).status_code == 403
    r = pm.post(f"/api/projects/{code}/client-meetings", json=add)
    assert r.status_code == 201, r.text
    assert _by_name(r.json())["专题研讨会"]["arrangement"] == "added"
    assert pm.post(f"/api/projects/{code}/client-meetings", json=add).status_code == 409
    # 恢复默认
    r = pm.post(url, json={"action": "restore", "reason": "客户改主意"})
    assert _by_name(r.json())[target]["arrangement"] == "" and _by_name(r.json())[target]["changed"] is False
    # 每次改动计划版本 +1、标“需客户确认”；审计不记理由原文
    with SessionLocal() as db:
        vs = db.scalars(select(PlanVersion).where(PlanVersion.project_id == _pid(code))).all()
        assert len(vs) == 5 and all(v.client_meeting for v in vs)
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "plan.meeting", AuditLog.project_code == code,
                                                 AuditLog.result == "allowed")).all()
        assert len(rows) == 5
        assert all("客户" not in str(a.detail) for a in rows)


def test_meeting_guard_blocks_secret_reason():
    code, _, pm = _clients()
    name = next(iter(_by_name(_items(pm, code))))
    r = pm.post(f"/api/projects/{code}/client-meetings/{name}",
                json={"action": "skip", "reason": "口令 password=Admin@12345"})
    assert r.status_code == 422


def test_skipped_meeting_leaves_week_meetings():
    code, member, pm = _clients()
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == pm.username))
        before = [x for x in pm_line.week_meetings(db, u, clock.today())["items"] if x["project_code"] == code]
    d = clock.today().isoformat()
    r = pm.post(f"/api/projects/{code}/client-meetings", json={"name": "专题研讨会", "date": d, "reason": "加会"})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == pm.username))
        now = [x for x in pm_line.week_meetings(db, u, clock.today())["items"] if x["project_code"] == code]
    assert len(now) == len(before) + 1 and any(x["name"] == "专题研讨会" for x in now)
    pm.post(f"/api/projects/{code}/client-meetings/专题研讨会", json={"action": "skip", "reason": "取消"})
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == pm.username))
        again = [x for x in pm_line.week_meetings(db, u, clock.today())["items"] if x["project_code"] == code]
    assert len(again) == len(before)


def test_handover_draft_edit_confirm_moves_work():
    code, member, pm = _clients()
    giver = member.get("/api/auth/me").json()["username"]
    taker_name = create_user(("consultant",), {code: "member"})[0]
    pid = _pid(code)
    with SessionLocal() as db:
        db.add(Confirmation(project_id=pid, kind="方案取舍", title="制度包第 4.2 条审批口径", agent="方案设计 Agent",
                            created_by=giver))
        db.add(Confirmation(project_id=pid, kind="方案取舍", title="已处理的卡", agent="方案设计 Agent",
                            created_by=giver, status="resolved"))
        d = db.scalars(select(Deliverable).where(Deliverable.project_id == pid).order_by(Deliverable.code)).first()
        d.updated_by, d.status = giver, "drafting"
        db.commit()
    body = {"from_user": giver, "to_user": taker_name}
    url = f"/api/projects/{code}/handovers"
    assert member.post(url, json=body).status_code == 403
    assert pm.post(url, json={"from_user": giver, "to_user": giver}).status_code == 422
    r = pm.post(url, json=body)
    assert r.status_code == 201, r.text
    h = r.json()
    assert h["status"] == "draft" and h["summary"]
    assert h["counts"] == {"todos": 1, "deliverables": 1, "interviews": 0}
    # 摘要可改；改过的先过机密级检测
    hu = f"{url}/{h['id']}/confirm"
    assert pm.post(hu, json={"summary": "密钥 " + "AKIA" + "ABCDEFGHIJKLMNOP"}).status_code == 422
    r = pm.post(hu, json={"summary": "制度包主写 1 份，4.2 条审批口径待定。"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "done" and r.json()["summary"] == "制度包主写 1 份，4.2 条审批口径待定。"
    assert pm.post(hu, json={"summary": "再来一次"}).status_code == 409
    with SessionLocal() as db:
        open_cards = db.scalars(select(Confirmation).where(Confirmation.project_id == pid,
                                                           Confirmation.status == "open")).all()
        assert all(c.created_by == taker_name for c in open_cards if c.title == "制度包第 4.2 条审批口径")
        assert db.scalar(select(Confirmation).where(Confirmation.title == "已处理的卡",
                                                    Confirmation.project_id == pid)).created_by == giver
        assert db.get(Deliverable, d.id).updated_by == taker_name
        a = db.scalars(select(AuditLog).where(AuditLog.action == "project.handover", AuditLog.project_code == code,
                                              AuditLog.result == "allowed")).all()
        assert len(a) == 2 and all("4.2" not in str(x.detail) for x in a)
    lst = pm.get(url).json()["items"]
    assert lst[0]["status"] == "done" and lst[0]["from_user"] == giver
    assert member.get(url).status_code == 200


def test_handover_non_member_rules():
    code, member, pm = _clients()
    giver = member.get("/api/auth/me").json()["username"]
    outsider_name = create_user(("consultant",), {})[0]
    r = pm.post(f"/api/projects/{code}/handovers", json={"from_user": giver, "to_user": outsider_name})
    assert r.status_code == 422
    out = logged_in_client(app, create_user(("consultant",), {}))
    assert out.get(f"/api/projects/{code}/handovers").status_code == 404
    assert out.get(f"/api/projects/{code}/client-meetings").status_code == 404
