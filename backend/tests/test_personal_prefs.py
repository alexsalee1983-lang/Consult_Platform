"""六期 C3 个人设置（#918，对应 #910 第 11 项）：通知方式、默认首页人人可改，只影响自己。

通知：默认只推“今天必须”和超时，其余进每日汇总；可改成每张卡都推送。默认首页只能选本人角色能进的页。
"""
from app.main import app
from tests.conftest import logged_in_client


def test_me_returns_default_prefs(make_user):
    c = logged_in_client(app, make_user(("consultant",)))
    try:
        prefs = c.get("/api/auth/me").json()["prefs"]
        assert prefs["notify_mode"] == "urgent"
        assert prefs["notify_digest"] is True
        assert prefs["home_page"] == "my-tasks"
        assert {o["key"] for o in prefs["home_options"]} == {"my-tasks", "projects", "kb-health", "kb-intake"}
    finally:
        c.close()


def test_update_prefs_only_affects_self(make_user):
    a = logged_in_client(app, make_user(("consultant",)))
    b = logged_in_client(app, make_user(("consultant",)))
    try:
        r = a.put("/api/auth/prefs", json={"notify_mode": "all", "notify_digest": False, "home_page": "projects"})
        assert r.status_code == 200, r.text
        assert r.json()["prefs"]["notify_mode"] == "all"
        me = a.get("/api/auth/me").json()["prefs"]
        assert (me["notify_mode"], me["notify_digest"], me["home_page"]) == ("all", False, "projects")
        other = b.get("/api/auth/me").json()["prefs"]
        assert (other["notify_mode"], other["home_page"]) == ("urgent", "my-tasks")
    finally:
        a.close()
        b.close()


def test_home_page_limited_to_role_pages(make_user):
    expert = logged_in_client(app, make_user(("knowledge_expert",)))
    admin = logged_in_client(app, make_user(("knowledge_admin",)))
    try:
        # 知识专家没有“我的项目”；健康总览全体业务角色只读（六期 A170）
        assert expert.put("/api/auth/prefs", json={"home_page": "projects"}).status_code == 422
        assert expert.put("/api/auth/prefs", json={"home_page": "kb-health"}).status_code == 200
        assert expert.put("/api/auth/prefs", json={"home_page": "kb-intake"}).status_code == 200
        assert admin.put("/api/auth/prefs", json={"home_page": "kb-health"}).status_code == 200
        assert admin.put("/api/auth/prefs", json={"notify_mode": "sometimes"}).status_code == 422
    finally:
        expert.close()
        admin.close()


def test_non_business_roles_have_no_home_choice(make_user):
    c = logged_in_client(app, make_user(("sys_admin",)))
    try:
        assert c.get("/api/auth/me").json()["prefs"]["home_options"] == []
        assert c.put("/api/auth/prefs", json={"home_page": "my-tasks"}).status_code == 422
        assert c.put("/api/auth/prefs", json={"notify_mode": "all"}).status_code == 200
    finally:
        c.close()


def test_prefs_requires_csrf(make_user):
    c = logged_in_client(app, make_user(("consultant",)))
    try:
        del c.headers["X-CSRF-Token"]
        assert c.put("/api/auth/prefs", json={"notify_mode": "all"}).status_code == 403
    finally:
        c.close()
