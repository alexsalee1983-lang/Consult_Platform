"""#1525 A226：规则与阈值 › 交付规则补齐（总成 v3.2 7.1、第四节、5.7；v7 rules-deliv）。

任务超时（提醒 / 升级）、回收催办间隔、每日现场场次上限、材料截止天数、延期预警两条阈值登记为交付规则项：
缺省与改前写死的值一致；改值走负责人审批卡，批准前旧值生效；读取处改读规则集；项目经理只读。"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.main import app
from app.models import Confirmation, Project, RuntimeConfigItem, RuntimeConfigVersion
from app.project import interview_plan, loops, materials, my_tasks
from app.services import rule_set, runtime_config
from .conftest import create_user, logged_in_client

RULES = "/api/settings/rules"
APPROVALS = "/api/settings/approvals"


@pytest.fixture(autouse=True)
def _clean():
    def wipe():
        with SessionLocal() as db:
            db.execute(delete(RuntimeConfigItem))
            db.execute(delete(RuntimeConfigVersion))
            db.commit()
        runtime_config.reset_process_state()

    wipe()
    yield
    wipe()


@pytest.fixture
def people():
    made = {"kadmin": create_user(("knowledge_admin",)), "lead": create_user(("project_lead",)),
            "pm": create_user(("consultant",), projects={"BANK-A": "manager"})}
    clients = {k: logged_in_client(app, u) for k, u in made.items()}
    yield clients, made
    for c in clients.values():
        c.__exit__(None, None, None)


def _approve(c, values: dict) -> None:
    r = c["kadmin"].post(RULES, json={"reason": "按客户节奏调整", "values": values})
    assert r.status_code == 201, r.text
    vid = r.json()["id"]
    card = next(x for x in c["lead"].get(APPROVALS).json()["cards"] if x["id"] == vid)
    assert card["kind"] == "rules"
    assert c["lead"].post(f"{APPROVALS}/{vid}/approve").status_code == 200


def test_defaults_match_previous_behaviour_and_listed_in_delivery_tab(people):
    c, _ = people
    assert rule_set.task_timeouts() == (loops.REMIND_WORKDAYS, loops.ESCALATE_DAYS) == (3, 7)
    assert rule_set.delivery_value(rule_set.CHASE_INTERVAL_KEY) == materials.CHASE_INTERVAL_DAYS == 3
    assert rule_set.delivery_value(rule_set.ONSITE_DAILY_MAX_KEY) == 4
    assert rule_set.delivery_value(rule_set.DELAY_PCT_KEY) == 20
    assert rule_set.delivery_value(rule_set.DELAY_SHIFT_KEY) == 3
    assert rule_set.delivery_value(rule_set.MATERIAL_LEAD_KEY) == 3
    assert loops.remind_text(1) == loops.REMIND_TEXT[1] and loops.remind_text(2) == loops.REMIND_TEXT[2]
    body = c["pm"].get(RULES).json()
    delivery = {i["key"]: i for i in body["items"] if i["group"] == "delivery" and i["key"] not in rule_set.TIER_KEYS}
    assert set(rule_set.DELIVERY_DEFAULTS) | {rule_set.RETENTION_KEY} == set(delivery)
    for k, v in rule_set.DELIVERY_DEFAULTS.items():
        assert delivery[k]["value"] == delivery[k]["default"] == v and delivery[k]["label"]
    assert body["can_propose"] is False and body["mode"] == "readonly"                  # 项目经理只读


def test_project_manager_cannot_propose_and_bad_values_rejected(people):
    c, _ = people
    key = rule_set.TASK_REMIND_KEY
    assert c["pm"].post(RULES, json={"reason": "x", "values": {key: 2}}).status_code == 403
    assert c["kadmin"].post(RULES, json={"reason": "x", "values": {key: 0}}).status_code == 422
    assert c["kadmin"].post(RULES, json={"reason": "x", "values": {key: 2.5}}).status_code == 422
    r = c["kadmin"].post(RULES, json={"reason": "x", "values": {rule_set.TASK_ESCALATE_KEY: 3}})   # 升级不晚于提醒
    assert r.status_code == 422 and "升级" in r.json()["detail"]


def test_task_timeout_change_needs_approval_then_drives_reminders(people):
    c, made = people
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == "BANK-A"))
        created = datetime(2026, 11, 2, 9, tzinfo=timezone.utc)          # 周一
        card = Confirmation(project_id=p.id, kind="方案取舍", title="值守模式A226", agent="x", agent_code="",
                            options=[{"key": "A", "text": "托管"}], recommendation="A", reason="r", impact="i",
                            created_by=made["pm"][0], created_at=created)
        db.add(card)
        db.commit()
        cid = card.id
    try:
        r = c["kadmin"].post(RULES, json={"reason": "节奏更紧", "values": {rule_set.TASK_REMIND_KEY: 1,
                                                                          rule_set.TASK_ESCALATE_KEY: 2}})
        assert r.status_code == 201
        with SessionLocal() as db:                                         # 批准前旧值继续生效
            loops.scan_reminders(db, now=created + timedelta(days=1))
            assert db.get(Confirmation, cid).remind_stage == 0
            assert my_tasks.remind_stage(created, created + timedelta(days=2)) == 0
        assert c["lead"].post(f"{APPROVALS}/{r.json()['id']}/approve").status_code == 200
        with SessionLocal() as db:
            loops.scan_reminders(db, now=created + timedelta(days=1))
            assert db.get(Confirmation, cid).remind_stage == 1
            loops.scan_reminders(db, now=created + timedelta(days=2))
            assert db.get(Confirmation, cid).remind_stage == 2
            assert my_tasks.remind_stage(created, created + timedelta(days=2)) == 2
        assert loops.remind_text(1) == "（已 1 个工作日未处理）"
        assert loops.remind_text(2, "业务负责人") == "（已 2 天未处理，已升级业务负责人）"
    finally:
        with SessionLocal() as db:
            db.execute(delete(Confirmation).where(Confirmation.id == cid))
            db.commit()


def test_onsite_daily_max_caps_schedule_and_follows_rule(people):
    c, _ = people
    people_ = [{"name": f"人{i}", "role": "安全分析"} for i in range(6)]
    window = {"start": "2027-03-08", "end": "2027-03-09"}                   # 周一、周二
    loose = interview_plan.schedule(people_, window, minutes={"安全分析": 30})
    assert max(_per_day(loose).values()) > 4                                  # 不限时一天排得下 6 场
    capped = interview_plan.schedule(people_, window, minutes={"安全分析": 30}, daily_max=4)
    assert max(_per_day(capped).values()) == 4 and capped["counts"]["sessions"] == 6
    _approve(c, {rule_set.ONSITE_DAILY_MAX_KEY: 2})
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.code == "BANK-A"))
        out = interview_plan.schedule_for(project, {"people": people_, "window": window})
    assert max(_per_day(out).values()) == 2 and out["counts"]["sessions"] == 4 and len(out["unscheduled"]) == 2


def test_chase_interval_reads_rule(people, monkeypatch):
    c, _ = people
    _approve(c, {rule_set.CHASE_INTERVAL_KEY: 10})
    with SessionLocal() as db:
        assert rule_set.delivery_value(rule_set.CHASE_INTERVAL_KEY, db) == 10
        seen: list[int] = []
        orig = rule_set.delivery_value
        monkeypatch.setattr(rule_set, "delivery_value", lambda k, d=None: seen.append(orig(k, d)) or seen[-1])
        materials.scan_chases(db)
        assert seen == [10]


def _per_day(out: dict) -> dict[str, int]:
    n: dict[str, int] = {}
    for s in out["sessions"]:
        n[s["date"]] = n.get(s["date"], 0) + 1
    return n
