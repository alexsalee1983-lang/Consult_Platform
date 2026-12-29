"""六期 #1767（总成附录 F.7）：代理期（请假代理）——账户区设起止日与代理人（须同项目成员）；
期间本人卡同时进代理人“我的任务”并标“代 〈某人〉”；代理动作审计记“代理”；签署不可代理（403）。"""
import secrets
from datetime import timedelta

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Confirmation, Project, User

from .conftest import create_user, logged_in_client


def _project() -> tuple[str, int]:
    code = f"PX-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        db.add(p)
        db.commit()
        return code, p.id


def _period(days: int = 3, start: int = 0) -> dict:
    return {"start": (clock.today() + timedelta(days=start)).isoformat(),
            "end": (clock.today() + timedelta(days=start + days)).isoformat()}


def _named(user: tuple, name: str) -> None:
    with SessionLocal() as db:
        db.scalar(select(User).where(User.username == user[0])).display_name = name
        db.commit()


def _setup():
    code, pid = _project()
    boss = create_user(("consultant",), {code: "manager"})
    mate = create_user(("consultant",), {code: "member"})
    _named(boss, "王经理")
    with SessionLocal() as db:
        c = Confirmation(project_id=pid, kind="scope", title="确认值班模式", agent="方案设计 Agent", recommendation="A")
        db.add(c)
        db.commit()
        cid = c.id
    return code, boss, mate, cid


def test_proxy_must_be_member_of_a_shared_project():
    code, boss, _mate, _cid = _setup()
    other_code, _ = _project()
    stranger = create_user(("consultant",), {other_code: "member"})
    with logged_in_client(app, boss) as c:
        r = c.put("/api/me/proxy", json={"proxy": stranger[0], **_period()})
        assert r.status_code == 422 and "同项目成员" in r.json()["detail"]
        assert c.put("/api/me/proxy", json={"proxy": boss[0], **_period()}).status_code == 422
        bad = {"proxy": stranger[0], "start": clock.today().isoformat(),
               "end": (clock.today() - timedelta(days=1)).isoformat()}
        assert c.put("/api/me/proxy", json=bad).status_code == 422
        assert c.get("/api/me/proxy").json()["mine"] is None


def test_cards_show_for_proxy_marked_and_clear_after_revoke():
    code, boss, mate, cid = _setup()
    with logged_in_client(app, mate) as m:
        assert not [t for t in m.get("/api/my-tasks").json()["tasks"] if t["ref_id"] == cid and t["kind"] == "confirmation"]
    with logged_in_client(app, boss) as c:
        r = c.put("/api/me/proxy", json={"proxy": mate[0], **_period()})
        assert r.status_code == 200, r.text
        assert r.json()["mine"]["proxy"] == mate[0]
        mine = [t for t in c.get("/api/my-tasks").json()["tasks"] if t["ref_id"] == cid]
        assert mine and mine[0]["proxy_for"] == ""                   # 本人卡仍在本人这里，不标代
    with logged_in_client(app, mate) as m:
        got = [t for t in m.get("/api/my-tasks").json()["tasks"] if t["ref_id"] == cid and t["kind"] == "confirmation"]
        assert len(got) == 1 and got[0]["proxy_for"] == boss[0] and got[0]["proxy_label"] == "代 王经理"
        assert m.get("/api/me/proxy").json()["covering"][0]["user"] == boss[0]
    with logged_in_client(app, boss) as c:
        assert c.delete("/api/me/proxy").status_code == 200
    with logged_in_client(app, mate) as m:
        assert not [t for t in m.get("/api/my-tasks").json()["tasks"] if t["proxy_for"]]


def test_future_period_not_active_yet():
    code, boss, mate, cid = _setup()
    with logged_in_client(app, boss) as c:
        assert c.put("/api/me/proxy", json={"proxy": mate[0], **_period(start=2)}).status_code == 200
    with logged_in_client(app, mate) as m:
        assert not [t for t in m.get("/api/my-tasks").json()["tasks"] if t["proxy_for"]]


def test_proxy_action_audited_and_signing_refused():
    code, boss, mate, cid = _setup()
    with logged_in_client(app, boss) as c:
        assert c.put("/api/me/proxy", json={"proxy": mate[0], **_period()}).status_code == 200
    with logged_in_client(app, mate) as m:
        h = {"X-Proxy-For": boss[0]}
        r = m.post(f"/api/confirmations/{cid}/resolve", json={"choice": "A"}, headers=h)
        assert r.status_code < 500
        for path in (f"/api/projects/{code}/deliverables/D1/signoff/sign", f"/api/projects/{code}/gates/1/sign"):
            r = m.post(path, json={"comment": ""}, headers=h)
            assert r.status_code == 403 and "签署不可代理" in r.json()["detail"], path
        assert m.post("/api/deliverables/batch-sign", json={"items": []}, headers=h).status_code == 403
    with SessionLocal() as db:
        rows = list(db.scalars(select(AuditLog).where(AuditLog.actor == mate[0])))
    assert any('"proxy": "代理"' in r.detail and boss[0] in r.detail for r in rows)
    assert any(r.action == "proxy_denied" for r in rows)


def test_forged_proxy_header_not_marked():
    """没有有效代理期时带 X-Proxy-For 不会被记成代理（审计里不出现别人的名字）。"""
    code, boss, mate, cid = _setup()
    with logged_in_client(app, mate) as m:
        m.post(f"/api/confirmations/{cid}/resolve", json={"choice": "A"}, headers={"X-Proxy-For": boss[0]})
    with SessionLocal() as db:
        rows = list(db.scalars(select(AuditLog).where(AuditLog.actor == mate[0])))
    assert not any('"proxy"' in r.detail for r in rows)


def test_setting_period_audited():
    code, boss, mate, _cid = _setup()
    with logged_in_client(app, boss) as c:
        c.put("/api/me/proxy", json={"proxy": mate[0], **_period()})
    with SessionLocal() as db:
        assert db.scalar(select(AuditLog).where(AuditLog.actor == boss[0], AuditLog.action == "proxy_period_set"))


def test_signing_cards_never_borrowed():
    from app.project import my_tasks as mt

    assert {"deliverable_review", "resign", "deletion"} <= mt.NO_PROXY
