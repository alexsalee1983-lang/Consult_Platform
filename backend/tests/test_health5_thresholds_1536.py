"""六期 #1536 A235：五灯阈值读规则集（交付规则项），改值走负责人审批卡，健康卡带规则集版本（页脚显示）。

缺省与改前写死的 THRESH 一致；批准前旧值继续生效；黄灯起点须小于红灯起点。虚拟客户 BANK-A。"""
import pytest
from sqlalchemy import delete

from app.core.db import SessionLocal
from app.main import app
from app.models import RuntimeConfigItem, RuntimeConfigVersion
from app.project import health5
from app.services import rule_set, runtime_config
from .conftest import create_user, logged_in_client

RULES = "/api/settings/rules"
APPROVALS = "/api/settings/approvals"
OLD = {"进度": (1, 8), "范围": (1, 3), "证据": (1, 6), "客户": (1, 2), "投入": (10, 20)}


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
    yield clients
    for c in clients.values():
        c.__exit__(None, None, None)


def test_defaults_equal_previous_constants_and_listed_as_delivery_rules(people):
    assert health5.thresholds() == OLD
    items = {i["key"]: i for i in people["pm"].get(RULES).json()["items"]}
    for axis, (y, r) in OLD.items():
        ky, kr = rule_set.health_keys(axis)
        assert items[ky]["group"] == items[kr]["group"] == "delivery"
        assert items[ky]["value"] == y and items[kr]["value"] == r and axis in items[ky]["label"]


def test_threshold_change_goes_through_approval_card_then_card_shows_new_version(people):
    c = people
    ky, kr = rule_set.health_keys("范围")
    before = c["pm"].get("/api/projects/BANK-A/health").json()
    assert before["rule_version"] and before["rule_version"] in before["thresholds_note"]
    r = c["kadmin"].post(RULES, json={"reason": "试运行误报多，放宽范围灯", "values": {ky: 2, kr: 5}})
    assert r.status_code == 201, r.text
    assert health5.thresholds()["范围"] == (1, 3)                    # 批准前旧值继续生效
    card = next(x for x in c["lead"].get(APPROVALS).json()["cards"] if x["id"] == r.json()["id"])
    assert card["kind"] == "rules"
    assert c["lead"].post(f"{APPROVALS}/{r.json()['id']}/approve").status_code == 200
    assert health5.thresholds()["范围"] == (2, 5)
    after = c["pm"].get("/api/projects/BANK-A/health").json()
    assert after["rule_version"] != before["rule_version"]
    assert after["rule_version"] == c["pm"].get(RULES).json()["version"]


def test_yellow_must_be_below_red(people):
    ky, _ = rule_set.health_keys("客户")
    r = people["kadmin"].post(RULES, json={"reason": "x", "values": {ky: 2}})
    assert r.status_code == 422 and "黄灯" in r.json()["detail"]
