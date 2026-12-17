"""六期 C2（#917）：规则与阈值页。规则集只用 r# 版本，改动必须写理由，提交后生成“负责人审批卡”，
批准前旧值继续生效；运行层敏感项的二次确认并入同一种审批卡（咨询业务负责人批，发起人不能批自己的）。"""
import pytest
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import reconcile
from app.main import app
from app.models import AuditLog, RuntimeConfigItem, RuntimeConfigVersion, User
from app.project import my_tasks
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
            "lead2": create_user(("project_lead",)), "admin": create_user(("sys_admin",)),
            "consultant": create_user(("consultant",)),
            "both": create_user(("knowledge_admin", "project_lead")),
            "pm": create_user(("consultant",), projects={"BANK-A": "manager"})}
    clients = {k: logged_in_client(app, u) for k, u in made.items()}
    yield clients, made
    for c in clients.values():
        c.__exit__(None, None, None)


def _base_version() -> str:
    return reconcile.load_rules().version


def test_view_lists_items_with_ruleset_version(people):
    c, _ = people
    r = c["kadmin"].get(RULES)
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == _base_version() and body["version"].startswith("r")
    item = next(i for i in body["items"] if i["key"] == "reconcile.basis_banner_rate")
    assert item["label"] and item["value"] == item["default"] and item["since"] == ""
    assert body["can_propose"] is True and body["can_approve"] is False and body["mode"] == "propose"
    lead = c["lead"].get(RULES).json()
    assert lead["can_approve"] is True and lead["can_propose"] is False and lead["mode"] == "approve"
    assert lead["can_set_default"] is True and body["can_set_default"] is False
    # 54-v4：项目经理只读可进，不能提议
    pm = c["pm"].get(RULES)
    assert pm.status_code == 200 and pm.json()["mode"] == "readonly" and pm.json()["can_propose"] is False
    assert c["pm"].post(RULES, json={"reason": "x", "values": {"reconcile.discovery.window_days": 60}}).status_code == 403
    assert c["consultant"].get(RULES).status_code == 403
    assert c["admin"].get(RULES).status_code == 403


def test_change_requires_reason_and_valid_value(people):
    c, _ = people
    assert c["kadmin"].post(RULES, json={"reason": "", "values": {"reconcile.discovery.window_days": 60}}).status_code == 422
    assert c["kadmin"].post(RULES, json={"reason": "x", "values": {"nope": 1}}).status_code == 422
    assert c["kadmin"].post(RULES, json={"reason": "x", "values": {"reconcile.calibration.heavy": 3}}).status_code == 422
    assert c["consultant"].post(RULES, json={"reason": "x", "values": {"reconcile.discovery.window_days": 60}}).status_code == 403
    # 54-v4：知识管理员提议、业务负责人审批；负责人不直接提议
    assert c["lead"].post(RULES, json={"reason": "x", "values": {"reconcile.discovery.window_days": 60}}).status_code == 403
    assert c["lead"].post(f"{RULES}/rollback", json={"reason": "x", "to_version": 0}).status_code == 403


def test_propose_approve_bumps_version_and_old_value_holds_until_approved(people):
    c, made = people
    base = _base_version()
    r = c["kadmin"].post(RULES, json={"reason": "银行试算后调横幅线", "values": {"reconcile.basis_banner_rate": 90}})
    assert r.status_code == 201 and r.json()["status"] == "pending"
    vid = r.json()["id"]
    assert reconcile.load_rules().basis_banner_rate == 95                       # 批准前旧值继续生效
    cards = c["lead"].get(APPROVALS).json()["cards"]
    card = next(x for x in cards if x["id"] == vid)
    assert card["kind"] == "rules" and card["reason"] and card["items"][0]["old_value"] == 95
    # 审批卡进咨询业务负责人的“我的任务”
    with SessionLocal() as db:
        lead = db.scalar(select(User).where(User.username == made["lead"][0]))
        tasks = [t for t in my_tasks.collect(db, lead, routed=True) if t.kind == "approval"]
    assert [t.ref_id for t in tasks] == [vid] and tasks[0].group == "approve"
    assert c["kadmin"].post(f"{APPROVALS}/{vid}/approve").status_code == 403    # 知识管理员只能提议
    r = c["lead"].post(f"{APPROVALS}/{vid}/approve")
    assert r.status_code == 200 and r.json()["status"] == "applied"
    rules = reconcile.load_rules()
    assert rules.basis_banner_rate == 90 and rules.version != base
    body = c["kadmin"].get(RULES).json()
    assert body["version"] == rules.version
    item = next(i for i in body["items"] if i["key"] == "reconcile.basis_banner_rate")
    assert item["value"] == 90 and item["since"] == rules.version                 # 单项只显示“自 r# 起”
    assert body["history"][0]["ruleset"] == rules.version
    assert c["lead"].post(f"{APPROVALS}/{vid}/approve").status_code == 409
    with SessionLocal() as db:
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action.like("config.rules.%"))))
    assert {"config.rules.propose", "config.rules.approve"} <= {a.action for a in logs}
    assert all("银行试算" not in str(a.detail) for a in logs)                     # 审计不记理由原文


def test_proposer_cannot_approve_own_and_reject_keeps_old(people):
    c, _ = people
    vid = c["both"].post(RULES, json={"reason": "放宽", "values": {"reconcile.discovery.window_days": 120}}).json()["id"]
    assert c["both"].post(f"{APPROVALS}/{vid}/approve").status_code == 403
    with SessionLocal() as db:
        assert db.scalar(select(RuntimeConfigVersion.status).where(RuntimeConfigVersion.id == vid)) == "pending"
    r = c["lead2"].post(f"{APPROVALS}/{vid}/reject")
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert reconcile.load_rules().discovery_days == 90


def test_rollback_goes_through_same_approval(people):
    c, _ = people
    base = _base_version()
    vid = c["kadmin"].post(RULES, json={"reason": "调", "values": {"reconcile.discovery.zero_hit_min": 5}}).json()["id"]
    c["lead"].post(f"{APPROVALS}/{vid}/approve")
    assert reconcile.load_rules().zero_hit_min == 5
    r = c["kadmin"].post(f"{RULES}/rollback", json={"reason": "回到文件值", "to_version": 0})
    assert r.status_code == 201 and r.json()["status"] == "pending"
    assert reconcile.load_rules().zero_hit_min == 5
    c["lead"].post(f"{APPROVALS}/{r.json()['id']}/approve")
    rules = reconcile.load_rules()
    assert rules.zero_hit_min == 3 and rules.version not in (base, "")             # 回退也升版本
    assert c["kadmin"].post(f"{RULES}/rollback", json={"reason": "再回", "to_version": 0}).status_code == 409


def test_runtime_sensitive_change_goes_to_lead_approval_card(people):
    """运行层二次确认并入负责人审批卡：系统管理员提交敏感项，咨询业务负责人批。"""
    c, _ = people
    old = get_settings().llm_model_reasoning
    r = c["admin"].post("/api/admin/config-registry/runtime",
                        json={"reason": "切推理模型", "values": {"llm_model_reasoning": "model-x"}})
    vid = r.json()["id"]
    assert r.json()["status"] == "pending" and get_settings().llm_model_reasoning == old
    card = next(x for x in c["lead"].get(APPROVALS).json()["cards"] if x["id"] == vid)
    assert card["kind"] == "runtime" and card["items"][0]["key"] == "llm_model_reasoning"
    assert c["admin"].post(f"{APPROVALS}/{vid}/approve").status_code == 403
    assert c["lead"].post(f"{APPROVALS}/{vid}/approve").json()["status"] == "applied"
    assert get_settings().llm_model_reasoning == "model-x"
    # 规则改动不出现在运行层历史里，运行层回滚也不动规则
    c["kadmin"].post(RULES, json={"reason": "调", "values": {"reconcile.discovery.window_days": 60}})
    hist = c["admin"].get("/api/admin/config-registry/runtime/versions").json()["versions"]
    assert all(not i["key"].startswith(rule_set.PREFIX) for v in hist for i in v["items"])


def test_one_proposal_is_one_approval_card(people):
    """F24：一次提议（多项）只出一张审批卡。"""
    c, made = people
    vid = c["kadmin"].post(RULES, json={"reason": "银行试算调参", "values": {
        "reconcile.discovery.window_days": 60, "reconcile.calibration.heavy": 0.5}}).json()["id"]
    cards = [x for x in c["lead"].get(APPROVALS).json()["cards"] if x["kind"] == "rules"]
    assert [x["id"] for x in cards] == [vid] and len(cards[0]["items"]) == 2
    with SessionLocal() as db:
        lead = db.scalar(select(User).where(User.username == made["lead"][0]))
        tasks = [t for t in my_tasks.collect(db, lead, routed=True) if t.kind == "approval"]
    assert [t.ref_id for t in tasks] == [vid]


def test_writable_default_set_by_lead(people):
    """X21：可写率默认组合（产品 × 行业 × 地域）由业务负责人设定，写理由，直接生效并升 r#。"""
    c, _ = people
    url = f"{RULES}/writable-default"
    base = _base_version()
    assert c["lead"].get(RULES).json()["writable_default"] == {"product": "", "industry": "", "region": ""}
    body = {"reason": "本季度主推", "product": "SOC", "industry": "银行", "region": ""}
    assert c["kadmin"].post(url, json=body).status_code == 403
    assert c["pm"].post(url, json=body).status_code == 403
    assert c["lead"].post(url, json={**body, "reason": ""}).status_code == 422
    assert c["lead"].post(url, json={**body, "product": "NOPE"}).status_code == 422
    r = c["lead"].post(url, json=body)
    assert r.status_code == 201 and r.json()["status"] == "applied"
    v = c["kadmin"].get(RULES).json()
    assert v["writable_default"] == {"product": "SOC", "industry": "银行", "region": ""}
    assert v["version"] != base and reconcile.load_rules().version == v["version"]
    with SessionLocal() as db:
        assert rule_set.writable_default(db)["product"] == "SOC"
    assert c["lead"].post(url, json=body).status_code == 409                       # 与现值相同
    assert not [x for x in c["lead"].get(APPROVALS).json()["cards"] if x["kind"] == "rules"]


def test_single_urgency_key_change_parses_with_defaults(people):
    """C2 × B78：只改一项缺口权重或预估工时，其余取缺省，改后规则仍成立。"""
    c, _ = people
    for key in ("reconcile.urgency.severity.required", "reconcile.urgency.hours.方法"):
        r = c["kadmin"].post(RULES, json={"reason": "调权重", "values": {key: 3}})
        assert r.status_code in (200, 201), r.text


def test_d35_retention_shortening_is_sensitive_lead_card_and_only_new_projects(people):
    """#1152 D35（54-v4 sens54）：默认保留期在 交付规则 页签提议；缩短是敏感项，出负责人审批卡，
    批准前旧值继续生效；批准后只对新立项生效（已立项的保留原值，合同要点卡另有约定的按合同）。"""
    import secrets

    from app.project import configs, retention

    c, made = people
    key = rule_set.RETENTION_KEY
    body = c["pm"].get(RULES).json()
    item = next(i for i in body["items"] if i["key"] == key)
    assert item["group"] == "delivery" and item["value"] == item["default"] == retention.DEFAULT_MONTHS
    assert {i["group"] for i in body["items"] if i["key"] != key and i["key"] not in rule_set.TIER_KEYS
            and i["key"] not in rule_set.DELIVERY_DEFAULTS} == {"kb"}
    assert {i["group"] for i in body["items"] if i["key"] in rule_set.TIER_KEYS} == {"delivery"}   # #1523 A224
    assert c["kadmin"].post(RULES, json={"reason": "x", "values": {key: 25}}).status_code == 422
    with SessionLocal() as db:
        mgr = db.scalar(select(User).where(User.username == made["lead"][0]))
        old = configs.create(db, actor="t", code=f"RT-{secrets.token_hex(3).upper()}", tier="standard",
                             manager=mgr, product="SOC", industry="银行")
        assert old.retention_months == retention.DEFAULT_MONTHS
        old_id = old.id
    r = c["kadmin"].post(RULES, json={"reason": "客户制度要求缩短", "values": {key: 3}})
    assert r.status_code == 201
    vid = r.json()["id"]
    card = next(x for x in c["lead"].get(APPROVALS).json()["cards"] if x["id"] == vid)
    assert "敏感" in card["title"] and card["items"][0]["sensitive"] is True
    assert card["items"][0]["old_value"] == retention.DEFAULT_MONTHS and card["items"][0]["label"].startswith("默认保留期")
    with SessionLocal() as db:
        assert rule_set.default_retention_months(db) == retention.DEFAULT_MONTHS   # 批准前旧值继续生效
    assert c["lead"].post(f"{APPROVALS}/{vid}/approve").status_code == 200
    with SessionLocal() as db:
        assert rule_set.default_retention_months(db) == 3
        new = configs.create(db, actor="t", code=f"RT-{secrets.token_hex(3).upper()}", tier="standard",
                             manager=mgr, product="SOC", industry="银行")
        assert new.retention_months == 3
        assert db.get(type(new), old_id).retention_months == retention.DEFAULT_MONTHS   # 已立项的不变
    body = c["kadmin"].get(RULES).json()
    assert body["history"][0]["items"][0]["sensitive"] is True
    # 延长不是敏感项（同样走审批卡）
    r = c["kadmin"].post(RULES, json={"reason": "恢复", "values": {key: 6}})
    card = next(x for x in c["lead"].get(APPROVALS).json()["cards"] if x["id"] == r.json()["id"])
    assert "敏感" not in card["title"] and card["items"][0]["sensitive"] is False
