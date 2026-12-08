"""六期 A170（#987）：54-v4 可见性一次落地的后端部分。只用虚拟账号与虚拟项目。

- 健康总览：全体业务角色只读（顾问、项目经理也能看），系统管理员、安全审计员 403；
- 默认首页：健康总览对全体业务角色可选；
- /api/auth/me 带 manages_projects：是不是任一项目的项目经理（规则与阈值对项目经理只读）；
- 资料删除：安全审计员只读，确认、取消 403。
"""
import pytest

from app.main import app

from .conftest import create_user, logged_in_client

READ_ONLY_HEALTH = [
    "/api/kb/health/overview",
    "/api/kb/health/cell?product=SOC&domain=GOV",
    "/api/kb/health/revision-monthly",
]
BUSINESS = [("consultant",), ("project_lead",), ("knowledge_expert",), ("knowledge_admin",)]


@pytest.mark.parametrize("path", READ_ONLY_HEALTH)
@pytest.mark.parametrize("roles", BUSINESS)
def test_health_overview_readable_by_all_business_roles(roles, path):
    c = logged_in_client(app, create_user(roles))
    try:
        assert c.get(path).status_code == 200, (roles, path)
    finally:
        c.close()


@pytest.mark.parametrize("path", READ_ONLY_HEALTH)
@pytest.mark.parametrize("roles", [("sys_admin",), ("security_auditor",)])
def test_health_overview_hidden_from_admin_and_auditor(roles, path):
    c = logged_in_client(app, create_user(roles))
    try:
        assert c.get(path).status_code == 403
    finally:
        c.close()


def test_health_writes_stay_knowledge_only():
    """只读放开不等于能改：顾问仍不能处理健康页里的认可卡、调月度优先级。"""
    c = logged_in_client(app, create_user(("consultant",)))
    try:
        assert c.get("/api/kb/health/link-pool").status_code == 403          # 待挂载池：知识管理员、本专业专家
        assert c.post("/api/kb/health/link-pool/items/1", json={"control_ids": ["X"]}).status_code == 403
        assert c.post("/api/kb/health/month-plan/priority",
                      json={"gap_id": 1, "rank": 1, "reason": "先补这条"}).status_code == 403
        assert c.post("/api/kb/health/trial/1", json={"decision": "accept"}).status_code == 403
    finally:
        c.close()


@pytest.mark.parametrize("roles", BUSINESS)
def test_home_page_health_open_to_business(roles):
    c = logged_in_client(app, create_user(roles))
    try:
        keys = {o["key"] for o in c.get("/api/auth/me").json()["prefs"]["home_options"]}
        assert "kb-health" in keys
        assert c.put("/api/auth/prefs", json={"home_page": "kb-health"}).status_code == 200
    finally:
        c.close()


def test_me_manages_projects_flag():
    pm = logged_in_client(app, create_user(("consultant",), {"BANK-A": "manager"}))
    member = logged_in_client(app, create_user(("consultant",), {"GRID-B": "member"}))
    sa = logged_in_client(app, create_user(("sys_admin",)))
    try:
        assert pm.get("/api/auth/me").json()["manages_projects"] is True
        assert member.get("/api/auth/me").json()["manages_projects"] is False
        assert sa.get("/api/auth/me").json()["manages_projects"] is False
    finally:
        pm.close()
        member.close()
        sa.close()


def test_auditor_deletions_read_only():
    c = logged_in_client(app, create_user(("security_auditor",)))
    try:
        assert c.get("/api/deletions").status_code == 200
        assert c.post("/api/deletions/1/confirm", json={}).status_code == 403
        assert c.post("/api/deletions/1/cancel", json={}).status_code == 403
        assert c.get("/api/projects/BANK-A/deletions").status_code == 403
    finally:
        c.close()
