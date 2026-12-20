"""六期 #1822（总成附录 F.6）：通知勿扰与偏好服务端化。

1. 勿扰时段、周末设置存服务端，换设备（另一个会话）读到的一致；只能读写本人偏好。
2. 北京时间 20:00～08:00 与周末勿扰：只累计计数，接口返回 quiet，前端据此不弹提示条。
3. 本人是进行中场次（live / wrap_pending）的主问或记录人时自动勿扰；场次结束或不是本人即不算。
虚拟客户数据，项目用 test_deliverables._new_project 现建。
"""
from datetime import UTC, date, datetime

from app.core.db import SessionLocal
from app.main import app
from app.models import Meeting
from app.project import notifications as nt

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


def bj(s: str) -> datetime:
    """北京时间字符串 → UTC 时刻。"""
    return datetime.fromisoformat(s + "+08:00").astimezone(UTC)


def test_default_quiet_prefs_and_cross_device(make_user):
    who = make_user(("consultant",))
    a = logged_in_client(app, who)
    b = logged_in_client(app, who)          # 同一人另一个设备（另一个会话）
    other = logged_in_client(app, make_user(("consultant",)))
    try:
        p = a.get("/api/auth/me").json()["prefs"]
        assert (p["quiet_from"], p["quiet_to"], p["quiet_weekend"]) == ("20:00", "08:00", True)
        r = a.put("/api/auth/prefs", json={"quiet_from": "22:30", "quiet_to": "07:00", "quiet_weekend": False})
        assert r.status_code == 200, r.text
        p = b.get("/api/auth/me").json()["prefs"]
        assert (p["quiet_from"], p["quiet_to"], p["quiet_weekend"]) == ("22:30", "07:00", False)
        p = other.get("/api/auth/me").json()["prefs"]
        assert (p["quiet_from"], p["quiet_to"], p["quiet_weekend"]) == ("20:00", "08:00", True)
    finally:
        for c in (a, b, other):
            c.close()


def test_bad_quiet_time_rejected(make_user):
    c = logged_in_client(app, make_user(("consultant",)))
    try:
        for bad in ("25:00", "7:00", "08:60", "abc"):
            assert c.put("/api/auth/prefs", json={"quiet_from": bad}).status_code == 422, bad
        assert c.put("/api/auth/prefs", json={"quiet_from": "09:00", "quiet_to": "09:00"}).status_code == 200
    finally:
        c.close()


def test_in_quiet_hours_beijing():
    q = ("20:00", "08:00", True)
    assert not nt.in_quiet(bj("2026-12-16T10:00:00"), *q)        # 周三上午
    assert not nt.in_quiet(bj("2026-12-16T19:59:00"), *q)
    assert nt.in_quiet(bj("2026-12-16T20:00:00"), *q)
    assert nt.in_quiet(bj("2026-12-17T07:59:00"), *q)
    assert not nt.in_quiet(bj("2026-12-17T08:00:00"), *q)
    assert nt.in_quiet(bj("2026-12-19T11:00:00"), *q)            # 周六
    assert nt.in_quiet(bj("2026-12-20T11:00:00"), *q)            # 周日
    assert not nt.in_quiet(bj("2026-12-19T11:00:00"), "20:00", "08:00", False)
    assert nt.in_quiet(bj("2026-12-16T13:00:00"), "12:00", "14:00", False)   # 不跨夜
    assert not nt.in_quiet(bj("2026-12-16T13:00:00"), "09:00", "09:00", False)  # 起止相同 = 不设时段


def test_notifications_report_quiet_and_count(make_user, monkeypatch):
    c = logged_in_client(app, make_user(("consultant",)))
    try:
        monkeypatch.setattr(nt, "now", lambda: bj("2026-12-16T21:00:00"))
        d = c.get("/api/notifications").json()
        assert d["quiet"] is True and d["quiet_reason"] == "hours" and isinstance(d["unread"], int)
        monkeypatch.setattr(nt, "now", lambda: bj("2026-12-19T11:00:00"))
        assert c.get("/api/notifications").json()["quiet_reason"] == "weekend"
        monkeypatch.setattr(nt, "now", lambda: bj("2026-12-16T10:00:00"))
        d = c.get("/api/notifications").json()
        assert (d["quiet"], d["quiet_reason"]) == (False, "")
        c.put("/api/auth/prefs", json={"quiet_from": "09:00", "quiet_to": "11:00"})
        assert c.get("/api/notifications").json()["quiet_reason"] == "hours"
    finally:
        c.close()


def test_live_session_lead_or_scribe_is_quiet(monkeypatch):
    code = _new_project()
    lu, su, ou = (create_user(("consultant",), {code: "member"}) for _ in range(3))
    lead, scribe, outsider = (logged_in_client(app, u) for u in (lu, su, ou))
    try:
        monkeypatch.setattr(nt, "now", lambda: bj("2026-12-16T10:00:00"))   # 周三上午
        base = f"/api/projects/{code}/research/sessions"
        r = lead.post(base, json={"kind": "interview", "dept": "信息科技部", "role_layer": "管理层",
                                  "day": date(2026, 12, 21).isoformat(), "lead": lu[0], "scribe": su[0]})
        assert r.status_code == 201, r.text
        sid = r.json()["id"]
        assert lead.get("/api/notifications").json()["quiet"] is False            # 未开始不算
        assert lead.post(f"{base}/{sid}/start").status_code == 200
        for c in (lead, scribe):
            d = c.get("/api/notifications").json()
            assert (d["quiet"], d["quiet_reason"]) == (True, "duty")
        assert outsider.get("/api/notifications").json()["quiet"] is False      # 不是主问 / 记录人
        with SessionLocal() as db:
            m = db.get(Meeting, sid)
            m.status = "done"
            db.commit()
        assert lead.get("/api/notifications").json()["quiet"] is False           # 场次结束即恢复
    finally:
        for c in (lead, scribe, outsider):
            c.close()
