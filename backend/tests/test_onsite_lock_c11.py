"""六期 #1090 C11②：访谈记录锁（同一场次同时只一人写；框架 v0.5 D8）。

场次 = 项目 + 日期 + 受访角色。锁在一人手上时别人拿不到（409，告诉锁在谁手上）；持锁人心跳续期，超时自动释放；
离线自动保存后重新上线（resume）以后上线者为准接管，并提示与前一位持锁人的记录合并；结束本场须持锁或无人持锁，结束即释放。"""
from app.main import app
from app.project import onsite

from .conftest import create_user, logged_in_client
from .test_onsite_a109 import DAY, ROLE, _project  # noqa: F401  （_bank 模块夹具随导入生效）
from .test_onsite_a109 import _bank  # noqa: F401


def _pair(code: str):
    a = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    b = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    return a, b


def _lock(c, code, **kw):
    return c.post(f"/api/projects/{code}/survey/onsite/lock", json={"role": ROLE, "day": DAY, **kw})


def test_one_writer_per_session_and_release():
    code = _project()
    a, b = _pair(code)
    r = _lock(a, code)
    assert r.status_code == 200 and r.json()["mine"] and r.json()["merge_with"] is None
    assert _lock(a, code).status_code == 200                                  # 心跳续期
    r = _lock(b, code)
    assert r.status_code == 409 and "记录锁在" in r.json()["detail"]
    assert b.post(f"/api/projects/{code}/survey/onsite/lock", json={"role": "运维负责人", "day": DAY}).status_code == 200
    q = a.get(f"/api/projects/{code}/survey/onsite", params={"role": ROLE}).json()["questions"][0]["qid"]
    body = {"role": ROLE, "day": DAY, "picks": [{"qid": q, "pick": "yes"}]}
    r = b.post(f"/api/projects/{code}/survey/onsite/finish", json=body)
    assert r.status_code == 409 and "记录锁在" in r.json()["detail"]         # 不持锁的人不能结束本场
    assert a.post(f"/api/projects/{code}/survey/onsite/finish", json=body).status_code == 201
    assert _lock(b, code).status_code == 200                                  # 结束即释放
    assert b.request("DELETE", f"/api/projects/{code}/survey/onsite/lock",
                     params={"role": ROLE, "day": DAY}).status_code == 204
    assert _lock(a, code).json()["mine"]


def test_expired_lock_and_resume_later_online_wins(monkeypatch):
    code = _project()
    a, b = _pair(code)
    now = [1000.0]
    monkeypatch.setattr(onsite, "_clock", lambda: now[0])
    assert _lock(a, code).status_code == 200
    now[0] += onsite.LOCK_TTL + 1                                             # a 离线，锁超时
    r = _lock(b, code)
    assert r.status_code == 200 and r.json()["merge_with"] is None
    r = _lock(a, code, resume=True)                                           # a 带离线自动保存稿重新上线
    assert r.status_code == 200 and r.json()["mine"] and r.json()["merge_with"]   # 以后上线者为准，提示合并
    r = _lock(b, code)
    assert r.status_code == 409


def test_lock_refused_for_strict_project():
    strict = _project("strict")
    c = logged_in_client(app, create_user(("consultant",), {strict: "manager"}))
    assert _lock(c, strict).status_code == 422
