"""四期 A29：交付链运行按项目身份可见、统一收件箱（《平台规划刷新设计》2.2、3.2、4.1、第十一节第 7 条）。

- Agent 运行记录接口（/api/agent-activity/*）六期 #910 清单 5 已删除，任何角色 404。
- 项目侧：项目经理可重跑 / 暂停，项目成员只读（发起、取消 403），非成员 404。
- 我的任务：别人的卡隐藏；卡片统一格式；AI 超过预计 2 倍推“交付链延迟”卡给项目经理。
"""
from __future__ import annotations

import secrets
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.core.permissions import CONSULTANT
from app.main import app
from app.models import AgentRun, Project, User
from app.products import config
from app.project import configs

from .conftest import create_user, logged_in_client


@pytest.fixture(scope="module")
def proj():
    pm = create_user(roles=(CONSULTANT,))
    code = f"BANK-AA{secrets.token_hex(2).upper()}"
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == pm[0]))
        configs.create(db, actor=pm[0], code=code, tier="standard", manager=user, product="SOC")
    member = create_user((CONSULTANT,), {code: "member"})
    return code, pm, member


def _active_run(code: str, minutes_ago: int, status: str = "running", error: str = "") -> int:
    chain = config.product("SOC").chain
    k = next(i for i, s in enumerate(chain) if s.output)
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        for r in db.scalars(select(AgentRun).where(AgentRun.project_id == p.id)):
            r.status = "done"
        at = utcnow() - timedelta(minutes=minutes_ago)
        run = AgentRun(project_id=p.id, status=status, step_index=k, waiting_cards=[], card_ids=[], created_by="t",
                       created_at=at, updated_at=at, error=error)
        db.add(run)
        db.commit()
        return run.id


def test_agent_activity_api_removed():
    """六期 #910 清单 5：Agent 运行记录页已下线，/api/agent-activity/* 对任何角色都是 404。"""
    for roles in (("knowledge_admin",), ("project_lead",), (CONSULTANT,)):
        c = logged_in_client(app, create_user(roles))
        try:
            assert c.get("/api/agent-activity/knowledge").status_code == 404
            assert c.post("/api/agent-activity/knowledge/jobs/1/retry").status_code == 404
            assert c.get("/api/agent-activity/projects").status_code == 404
        finally:
            c.close()


def test_lead_not_member_cannot_enter_project(proj):
    code, _, _ = proj
    lead = logged_in_client(app, create_user(("project_lead",)))
    try:
        assert lead.get(f"/api/projects/{code}/panorama").status_code == 404
        assert lead.get(f"/api/projects/{code}/runs").status_code == 404
    finally:
        lead.close()


def test_member_is_read_only_manager_can_rerun_and_pause(proj):
    code, pm, member = proj
    rid = _active_run(code, 0, status="waiting")
    with logged_in_client(app, member) as c:
        assert c.get(f"/api/projects/{code}/runs").status_code == 200                # 成员可看
        assert c.get(f"/api/projects/{code}/panorama?runs=1").json()["can_manage_runs"] is False
        assert c.post(f"/api/projects/{code}/runs").status_code == 403               # 成员不能发起 / 重跑
        assert c.post(f"/api/projects/{code}/runs/{rid}/cancel").status_code == 403  # 成员不能暂停
    with logged_in_client(app, pm) as c:
        assert c.get(f"/api/projects/{code}/panorama?runs=1").json()["can_manage_runs"] is True
        assert c.post(f"/api/projects/{code}/runs/{rid}/cancel").status_code == 200


def test_delay_card_goes_to_manager_only(proj):
    code, pm, member = proj
    _active_run(code, 24 * 60)
    with logged_in_client(app, pm) as c:
        body = c.get("/api/my-tasks").json()
    delay = [t for t in body["tasks"] if t["kind"] == "run_delay" and t["project_code"] == code]
    assert len(delay) == 1 and delay[0]["link"] == f"/kb/card/stuck?ref={delay[0]['ref_id']}&project={code}"
    with logged_in_client(app, member) as c:
        assert not [t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "run_delay"]
    _active_run(code, 0)
    with logged_in_client(app, pm) as c:
        assert not [t for t in c.get("/api/my-tasks").json()["tasks"]
                    if t["kind"] == "run_delay" and t["project_code"] == code]


def test_inbox_cards_have_unified_format(proj):
    code, pm, _ = proj
    with logged_in_client(app, pm) as c:
        body = c.get("/api/my-tasks").json()
    assert {"pending", "minutes", "auto_done"} <= set(body)
    assert body["pending"] == len(body["tasks"])
    assert body["minutes"] == sum(t["minutes"] for t in body["tasks"])
    for t in body["tasks"]:
        assert t["blocked"] == ""                                                  # 别人的卡不出现
        assert t["situation"] and t["action"] and t["minutes"] >= 1 and t["impact_text"]
        assert "supplement" in t
