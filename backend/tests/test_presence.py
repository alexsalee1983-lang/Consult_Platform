"""六期 #1859（总成附录 F.4）：多人编辑“正在编辑”在线状态。

- 按（对象类型、对象编号、段落键）登记、续期、释放；内存 + TTL，不建表；
- 列表只给显示名与时间，不含正文；本人标 mine；多人同段并存；
- 过期自动消失；变化经 SSE 推送通道的 presence 名推出；
- 非项目成员 404（矩阵在 test_permissions）；只提示不阻止保存。只用虚拟数据。
"""
from __future__ import annotations

import pytest

from app.core.permissions import CONSULTANT
from app.main import app
from app.project import presence

from .conftest import create_user, logged_in_client

BASE = "/api/projects/BANK-A/presence"


@pytest.fixture(autouse=True)
def _clean():
    presence.reset()
    yield
    presence.reset()


def _user(name: str):
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.models import User

    u = create_user(roles=(CONSULTANT,), projects={"BANK-A": "member"})
    with SessionLocal() as db:
        db.scalar(select(User).where(User.username == u[0])).display_name = name
        db.commit()
    return u


@pytest.fixture(scope="module")
def two():
    a = logged_in_client(app, _user("顾问甲"))
    b = logged_in_client(app, _user("顾问乙"))
    yield a, b
    a.__exit__(None, None, None)
    b.__exit__(None, None, None)


def _body(section: str = "s1") -> dict:
    return {"kind": "deliverable", "obj": "D3", "section": section}


def _list(c) -> list[dict]:
    r = c.get(BASE, params={"kind": "deliverable", "obj": "D3"})
    assert r.status_code == 200, r.text
    return r.json()["items"]


def test_register_list_release(two):
    a, b = two
    r = a.post(BASE, json=_body())
    assert r.status_code == 200, r.text
    assert r.json()["ttl_seconds"] == presence.TTL_SECONDS
    items = _list(b)
    assert len(items) == 1
    it = items[0]
    assert it["section"] == "s1" and it["display_name"] == "顾问甲" and it["mine"] is False
    assert set(it) == {"section", "display_name", "mine", "since", "expires_at"}   # 不含正文、不外露账号编号
    assert _list(a)[0]["mine"] is True
    r = a.delete(BASE, params=_body())
    assert r.status_code == 200
    assert _list(b) == []


def test_renew_keeps_since_extends_expiry(two):
    a, _ = two
    now = [1000.0]
    presence.set_clock(lambda: now[0])
    try:
        a.post(BASE, json=_body())
        first = _list(a)[0]
        now[0] += 30
        a.post(BASE, json=_body())
        second = _list(a)[0]
        assert second["since"] == first["since"]
        assert second["expires_at"] > first["expires_at"]
        assert len(_list(a)) == 1
    finally:
        presence.set_clock(None)


def test_expiry(two):
    a, b = two
    now = [1000.0]
    presence.set_clock(lambda: now[0])
    try:
        a.post(BASE, json=_body())
        v = presence.version()
        now[0] += presence.TTL_SECONDS - 1
        assert len(_list(b)) == 1
        now[0] += 2
        assert _list(b) == []
        assert presence.version() != v          # 过期也算变化，推送通道据此通知各页
    finally:
        presence.set_clock(None)


def test_many_editors_coexist(two):
    a, b = two
    a.post(BASE, json=_body("s1"))
    b.post(BASE, json=_body("s1"))
    b.post(BASE, json=_body("s2"))
    items = _list(a)
    assert sorted((i["section"], i["display_name"]) for i in items) == [("s1", "顾问乙"), ("s1", "顾问甲"), ("s2", "顾问乙")]
    other = b.get(BASE, params={"kind": "deliverable", "obj": "D4"}).json()["items"]
    assert other == []                           # 别的对象互不串


def test_bad_keys_422(two):
    a, _ = two
    assert a.post(BASE, json={"kind": "deliverable", "obj": "D3", "section": "x" * 200}).status_code == 422
    assert a.post(BASE, json={"kind": "a b", "obj": "D3", "section": "s1"}).status_code == 422
    assert a.get(BASE, params={"kind": "deliverable", "obj": "<x>"}).status_code == 422


def test_outsider_404_and_not_listed():
    presence.reset()
    out = logged_in_client(app, create_user(roles=(CONSULTANT,), projects={"MFG-C": "member"}))
    try:
        assert out.post(BASE, json=_body()).status_code == 404
        assert out.get(BASE, params={"kind": "deliverable", "obj": "D3"}).status_code == 404
        assert presence.listing("BANK-A", "deliverable", "D3", user_id=0) == []
    finally:
        out.__exit__(None, None, None)


def test_version_bumps_and_push_snapshot_has_presence():
    from app.core.db import SessionLocal
    from app.services import push

    v0 = presence.version()
    presence.touch("BANK-A", "deliverable", "D3", "s1", user_id=1, name="甲")
    v1 = presence.version()
    assert v1 != v0
    presence.touch("BANK-A", "deliverable", "D3", "s1", user_id=1, name="甲")   # 续期不算变化，免得心跳刷屏
    assert presence.version() == v1
    presence.release("BANK-A", "deliverable", "D3", "s1", user_id=1)
    assert presence.version() != v1
    with SessionLocal() as db:
        assert push.snapshot(db)[presence.TABLE] == presence.version()


def test_capacity_limit():
    for i in range(presence.MAX_ENTRIES):
        presence.touch("BANK-A", "deliverable", "D3", f"s{i}", user_id=1, name="甲")
    with pytest.raises(presence.Full):
        presence.touch("BANK-A", "deliverable", "D3", "overflow", user_id=1, name="甲")
