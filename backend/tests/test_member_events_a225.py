"""六期 A225（#1524）：我方成员事件（加入 / 离开 / 换角色 / 转交）并入动态时间线、每人作业汇总、签署人换人。

虚拟客户数据；项目用 test_requirements_a73._clients 现建（一名项目成员 + 一名项目经理）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.errors import ServiceError
from app.models import (Confirmation, Deliverable, DeliverableSection, Meeting, MemberEvent, Project, SectionVersion,
                        SignOff, User)
from app.project import confirmations, deletion, member_events, quality

from .conftest import create_user, logged_in_client
from .test_requirements_a73 import _clients, app


def _pid(code: str) -> int:
    with SessionLocal() as db:
        return db.scalars(select(Project.id).where(Project.code == code)).one()


def _events(code: str) -> list[tuple[str, str, str, str, str]]:
    with SessionLocal() as db:
        return [(e.kind, e.username, e.from_role, e.to_role, e.to_user) for e in db.scalars(
            select(MemberEvent).where(MemberEvent.project_id == _pid(code)).order_by(MemberEvent.id))]


def _me(c) -> str:
    return c.get("/api/auth/me").json()["username"]


def test_join_role_leave_handover_each_write_one_event():
    code, member, pm = _clients()
    newbie = create_user(("consultant",), {})[0]
    url = f"/api/projects/{code}/members/{newbie}"
    assert pm.put(url, json={"project_role": "member"}).status_code == 200
    assert pm.put(url, json={"project_role": "member"}).status_code == 200      # 角色没变不记
    assert pm.put(url, json={"project_role": "manager"}).status_code == 200
    giver = _me(member)
    h = pm.post(f"/api/projects/{code}/handovers", json={"from_user": giver, "to_user": newbie}).json()
    assert pm.post(f"/api/projects/{code}/handovers/{h['id']}/confirm", json={}).status_code == 200
    assert pm.delete(f"/api/projects/{code}/members/{giver}").status_code == 200
    assert _events(code) == [("join", newbie, "", "member", ""), ("role", newbie, "member", "manager", ""),
                             ("handover", giver, "", "", newbie), ("leave", giver, "member", "", "")]


def test_timeline_merges_member_events_without_duplicates():
    code, member, pm = _clients()
    newbie = create_user(("consultant",), {})[0]
    assert pm.put(f"/api/projects/{code}/members/{newbie}", json={"project_role": "member"}).status_code == 200
    assert pm.put(f"/api/projects/{code}/members/{newbie}", json={"project_role": "manager"}).status_code == 200
    items = member.get(f"/api/projects/{code}/timeline").json()["items"]
    mine = [i for i in items if i.get("source") == "member"]
    assert [i["name"] for i in mine] == ["更换角色", "成员加入"]
    assert mine[0]["detail"]["from_role"] == "项目成员" and mine[0]["detail"]["to_role"] == "项目经理"
    assert not any(i["action"] in ("project.member", "project.member_remove") for i in items)   # 审计条不重复上
    # 按交付件过滤时不出成员事件
    only = member.get(f"/api/projects/{code}/timeline", params={"deliverable": "D1"}).json()["items"]
    assert not any(i.get("source") == "member" for i in only)


def test_timeline_pages_keep_member_events_once():
    code, member, pm = _clients()
    names = [create_user(("consultant",), {})[0] for _ in range(3)]
    for n in names:
        assert pm.put(f"/api/projects/{code}/members/{n}", json={"project_role": "member"}).status_code == 200
        pm.get(f"/api/projects/{code}/handovers")
        with SessionLocal() as db:   # 每次加人之间夹一条可见审计，让翻页切在事件之间
            from app.core import audit
            audit.record(db, actor="platform", action="project.phase_auto", result="allowed", project_code=code,
                         trigger="stage_exit")
    seen, before = [], None
    for _ in range(10):
        d = member.get(f"/api/projects/{code}/timeline", params={"limit": 1, **({"before": before} if before else {})})
        seen += [i["id"] for i in d.json()["items"] if i.get("source") == "member"]
        before = d.json()["next_before"]
        if not before:
            break
    assert len(seen) == 3 == len(set(seen))


def test_work_summary_counts_and_404():
    code, member, pm = _clients()
    who = _me(member)
    pid = _pid(code)
    with SessionLocal() as db:
        d = db.scalars(select(Deliverable).where(Deliverable.project_id == pid).order_by(Deliverable.code)).first()
        for seq in (1, 2):
            s = DeliverableSection(deliverable_id=d.id, seq=seq, title=f"第{seq}章", created_by=who)
            db.add(s)
            db.flush()
            for v in (1, 2):
                db.add(SectionVersion(section_id=s.id, version=v, body="示例", body_sha="x" * 64, author=who))
        db.add(Meeting(project_id=pid, kind="onsite", status="confirmed", created_by=who))
        db.add(Meeting(project_id=pid, kind="kickoff", created_by=who))
        db.add(SignOff(project_id=pid, deliverable_id=d.id, action="sign", revision=1, actor=who))
        db.add(SignOff(project_id=pid, deliverable_id=d.id, action="return", revision=1, actor=who))
        db.add(SignOff(project_id=pid, deliverable_id=d.id, action="submit", revision=1, actor=who))
        db.commit()
    r = pm.get(f"/api/projects/{code}/members/{who}/work")
    assert r.status_code == 200, r.text
    assert r.json()["counts"] == {"interviews": 1, "sections": 2, "signed": 1, "returned": 1}
    assert r.json()["active"] is True and r.json()["project_role"] == "项目成员"
    outsider = create_user(("consultant",), {})[0]
    assert pm.get(f"/api/projects/{code}/members/{outsider}/work").status_code == 404
    # 离开后仍可查（有成员事件）
    assert pm.delete(f"/api/projects/{code}/members/{who}").status_code == 200
    r = pm.get(f"/api/projects/{code}/members/{who}/work")
    assert r.status_code == 200 and r.json()["active"] is False and r.json()["events"][-1]["kind"] == "leave"
    out = logged_in_client(app, create_user(("consultant",), {}))
    assert out.get(f"/api/projects/{code}/members/{who}/work").status_code == 404


def test_signer_change_resets_pending_not_signed():
    code, member, pm = _clients()
    pid = _pid(code)
    second = create_user(("consultant",), {code: "manager"})
    with SessionLocal() as db:
        ds = db.scalars(select(Deliverable).where(Deliverable.project_id == pid).order_by(Deliverable.code)).all()
        ds[3].status, ds[4].status = "review", "signed"
        pending = ds[3].code
        db.commit()
    # 原签署人（第一位项目经理）改为成员：待签件给接任的项目经理出卡，已签件不动
    assert pm.put(f"/api/projects/{code}/members/{pm.username}", json={"project_role": "member"}).status_code == 200
    with SessionLocal() as db:
        cards = db.scalars(select(Confirmation).where(Confirmation.project_id == pid,
                                                     Confirmation.kind == member_events.SIGNER_KIND)).all()
        assert [(c.deliverable_code, c.created_by, c.status) for c in cards] == [(pending, second[0], "open")]
        p = db.get(Project, pid)
        assert member_events.sign_block(db, p, db.get(Deliverable, ds[3].id))
        assert member_events.sign_block(db, p, db.get(Deliverable, ds[4].id)) is None
        assert db.get(Deliverable, ds[4].id).status == "signed"
        u = db.scalar(select(User).where(User.username == second[0]))
        with pytest.raises(ServiceError) as e:
            quality.sign(db, u, p, db.get(Deliverable, ds[3].id))
        assert e.value.status == 409 and "签署人已换人" in str(e.value.detail)
        confirmations.resolve(db, u, cards[0], choice="A")
        assert member_events.sign_block(db, p, db.get(Deliverable, ds[3].id)) is None


def test_delete_project_clears_member_events():
    code, _, pm = _clients()
    newbie = create_user(("consultant",), {})[0]
    assert pm.put(f"/api/projects/{code}/members/{newbie}", json={"project_role": "member"}).status_code == 200
    assert _events(code)
    with SessionLocal() as db:
        counts = deletion.purge(db, db.get(Project, _pid(code)))
        db.commit()
    assert counts["member_events"] == 1 and _events(code) == []
