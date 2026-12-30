"""六期 #1523 A224（总成 v3.2 7.1“审阅分级”、附录 B #10，调研与数据同步优化方案第四节）：审阅分级签 / 审 / 看 / 免。

- 默认表：规则与阈值 › 交付规则按交付件类型取级（review_tier.Dn），走规则集审批卡；没改过的按产品配置。
- 交付件当前级别 = max（默认级，项目升级）；Agent 自检不过再升一级。项目只能升级，降级 422，只给项目经理。
- 审级：列出与产品基线的差异段和 Agent 标出项，与基线一致的段一键批量通过（审计只记段数与哈希）。
- 看级、免级不进签署链（提交签署 409）。虚拟客户数据。
"""
import json
from contextlib import contextmanager

import pytest
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Deliverable, Project, QualityReview, RuntimeConfigItem, RuntimeConfigVersion, User
from app.project import configs, deliverables, quality, review_tier
from app.services import rule_set, runtime_config

from .conftest import create_user, logged_in_client
from .test_quality import BODY1, BODY2, _draft, model, team  # noqa: F401

pytestmark = pytest.mark.usefixtures("no_kb_slots")

OUTLINE = ["现状概述", "主要差距"]


@pytest.fixture(autouse=True)
def _clean_rules():
    def wipe():
        with SessionLocal() as db:
            db.execute(delete(RuntimeConfigItem))
            db.execute(delete(RuntimeConfigVersion))
            db.commit()
        runtime_config.reset_process_state()

    wipe()
    yield
    wipe()


@contextmanager
def _client(user):
    c = logged_in_client(app, user)
    try:
        yield c
    finally:
        c.__exit__(None, None, None)


def _profile(monkeypatch, level: str, code: str = "D4", outline: list[str] | None = None) -> None:
    real = configs.snapshot

    def snap(db, project):
        s = dict(real(db, project))
        s["deliverables"] = [dict(d, review_profile=level, outline=outline if outline is not None else d.get("outline"))
                             if d["code"] == code else d for d in s["deliverables"]]
        return s
    monkeypatch.setattr(quality.configs, "snapshot", snap)


def _d(db, code: str, dcode: str = "D4") -> tuple[Project, Deliverable]:
    p = db.scalar(select(Project).where(Project.code == code))
    return p, db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == dcode))


def _url(code: str, tail: str, dcode: str = "D4") -> str:
    return f"/api/projects/{code}/deliverables/{dcode}/{tail}"


def _agent_write(code: str, seq: int, body: str, username: str) -> None:
    with SessionLocal() as db:
        p, d = _d(db, code)
        user = db.scalar(select(User).where(User.username == username))
        deliverables.write_section(db, user, p, d, seq, body, agent_code="report-writer")


def _approve(values: dict) -> None:
    km, lead = create_user(("knowledge_admin",)), create_user(("project_lead",))
    with _client(km) as c:
        r = c.post("/api/settings/rules", json={"reason": "按材料类型调整审阅分级", "values": values})
        assert r.status_code == 201, r.text
        vid = r.json()["id"]
    with _client(lead) as c:
        assert c.post(f"/api/settings/approvals/{vid}/approve").status_code == 200


# ---- 默认表按类型取级，走规则集审批卡 ----

def test_default_table_by_type_and_rule_change_goes_through_approval(team):  # noqa: F811
    code, member, *_ = team
    view = member.get(_url(code, "review-tier")).json()
    assert view["base"] == "sign" and view["level"] == "sign" and view["source"] == "product"   # D4 产品配置为签
    assert member.get(_url(code, "review-tier", "D1")).json()["base"] == "review"               # D1 产品配置 light = 审

    km = create_user(("knowledge_admin",))
    with _client(km) as c:
        rules = c.get("/api/settings/rules").json()
        item = next(i for i in rules["items"] if i["key"] == "review_tier.D4")
        assert item["group"] == "delivery" and item["label"].startswith("审阅分级") and item["value"] is None
        assert c.post("/api/settings/rules", json={"reason": "x", "values": {"review_tier.D4": "bogus"}}).status_code == 422
        r = c.post("/api/settings/rules", json={"reason": "现状评估报告改为审级", "values": {"review_tier.D4": "review"}})
        assert r.status_code == 201
    with SessionLocal() as db:
        card = next(x for x in rule_set.pending_cards(db) if x["id"] == r.json()["id"])
        assert card["kind"] == "rules" and card["items"][0]["label"] == "审阅分级 · 现状评估报告"
    assert member.get(_url(code, "review-tier")).json()["base"] == "sign"       # 批准前旧值继续生效
    lead = create_user(("project_lead",))
    with _client(lead) as c:
        assert c.post(f"/api/settings/approvals/{r.json()['id']}/approve").status_code == 200
    view = member.get(_url(code, "review-tier")).json()
    assert view["base"] == "review" and view["source"] == "rule"
    with _client(km) as c:                                                       # 已设的级再往下调是敏感项
        r = c.post("/api/settings/rules", json={"reason": "改为看级", "values": {"review_tier.D4": "glance"}})
    with SessionLocal() as db:
        assert "含敏感项" in next(x for x in rule_set.pending_cards(db) if x["id"] == r.json()["id"])["title"]


# ---- 项目只能升级，不能降级 ----

def test_project_raise_only_manager_and_downgrade_rejected(team):  # noqa: F811
    code, member, pm, _ = team
    _approve({"review_tier.D4": "glance"})
    assert pm.get(_url(code, "review-tier")).json()["level"] == "glance"
    r = member.post(_url(code, "review-tier"), json={"level": "review"})
    assert r.status_code == 403                                                  # 只给项目经理
    r = pm.post(_url(code, "review-tier"), json={"level": "review"})
    assert r.status_code == 200 and r.json()["level"] == "review" and r.json()["raised"] == "review"
    for lower in ("glance", "exempt", "review"):                                 # 降级、平级都拒
        assert pm.post(_url(code, "review-tier"), json={"level": lower}).status_code == 422
    assert pm.post(_url(code, "review-tier"), json={"level": "bogus"}).status_code == 422
    assert pm.post(_url(code, "review-tier"), json={"level": "sign"}).json()["level"] == "sign"
    _approve({"review_tier.D4": "exempt"})                                       # 默认表再降，项目升过的不跟着降
    assert pm.get(_url(code, "review-tier")).json()["level"] == "sign"
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                AuditLog.action == "deliverable.review_tier_raise")
                         .order_by(AuditLog.id)).all()
        assert [json.loads(x.detail)["level"] for x in log if x.result == "allowed"] == ["review", "sign"]


# ---- Agent 自检不过自动升一级 ----

def test_self_check_failure_raises_one_level(team):  # noqa: F811
    code, member, *_ = team
    _approve({"review_tier.D4": "review"})
    _draft(member, code)
    with SessionLocal() as db:
        p, d = _d(db, code)
        db.add(QualityReview(project_id=p.id, deliverable_id=d.id, revision=d.revision, status="done",
                             issues=[{"severity": "重要", "location": "第 1 章", "dimension": "口径冲突",
                                      "problem": "人数不一致", "suggestion": "改", "by": "agent"}],
                             created_by="t"))
        db.commit()
        assert review_tier.level(db, p, d) == "sign"
        assert review_tier.level(db, p, d, escalate=False) == "review"           # 评审时按未升级的级别（#1489 自己升）
        assert quality.review_profile(db, p, d) == "review"
    view = member.get(_url(code, "review-tier")).json()
    assert view["level"] == "sign" and view["escalated"] is True


# ---- 审级：与基线一致的段一键批量通过 ----

def test_bulk_pass_only_baseline_matching_sections(team, monkeypatch):  # noqa: F811
    code, member, pm, _ = team
    _profile(monkeypatch, "review", outline=OUTLINE + ["附录"])
    assert member.put(_url(code, "outline"), json={"titles": [*OUTLINE, "客户加的一章"]}).status_code == 200
    username = member.get("/api/auth/me").json()["username"]
    _agent_write(code, 1, BODY1, username)                                       # Agent 生成、人没改、基线有：一致
    _agent_write(code, 2, BODY2, username)
    assert member.put(_url(code, "sections/2"), json={"body": BODY2 + "顾问补一句。"}).status_code == 201   # 人改过
    _agent_write(code, 3, "客户要求的补充说明。", username)                     # 基线大纲没有这章：差异
    view = member.get(_url(code, "review-tier")).json()
    rows = {s["seq"]: s for s in view["sections"]}
    assert rows[1]["baseline_match"] and not rows[2]["baseline_match"] and not rows[3]["baseline_match"]
    assert view["bulk_passable"] == 1

    assert member.post(_url(code, "review/bulk-pass")).status_code == 403       # #1747：只给项目经理
    assert member.post(_url(code, "review/pass"), json={"seq": 2}).status_code == 403
    with SessionLocal() as db:
        denied = db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.result == "denied",
                                                   AuditLog.action.in_(("deliverable.review_bulk_pass",
                                                                        "deliverable.review_pass")))).all()
        assert len(denied) == 2 and all(json.loads(x.detail)["reason"] == "not_manager" for x in denied)
    assert not any(s["passed"] for s in member.get(_url(code, "review-tier")).json()["sections"])

    r = pm.post(_url(code, "review/bulk-pass"))
    assert r.status_code == 200, r.text
    rows = {s["seq"]: s for s in r.json()["sections"]}
    assert rows[1]["passed"] and not rows[2]["passed"] and not rows[3]["passed"]
    assert pm.post(_url(code, "review/bulk-pass")).status_code == 409           # 没有可批量通过的了
    r = pm.post(_url(code, "review/pass"), json={"seq": 2})
    assert r.status_code == 200, r.text
    assert r.json()["sections"][1]["passed"]                                     # 差异段逐条看
    with SessionLocal() as db:
        log = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                AuditLog.action == "deliverable.review_bulk_pass",
                                                AuditLog.result == "allowed")).all()[-1]
        detail = json.loads(log.detail)
        assert detail["sections"] == 1 and len(detail["sha"]) == 64 and BODY1[:6] not in log.detail
    _agent_write(code, 1, BODY1 + "（更新）", username)                         # 改了就不再算通过
    assert not member.get(_url(code, "review-tier")).json()["sections"][0]["passed"]


def test_bulk_pass_skips_agent_flagged_sections_and_only_review_level(team, monkeypatch):  # noqa: F811
    code, member, *_ = team
    _profile(monkeypatch, "review", outline=OUTLINE)
    assert member.put(_url(code, "outline"), json={"titles": OUTLINE}).status_code == 200
    username = member.get("/api/auth/me").json()["username"]
    _agent_write(code, 1, BODY1, username)
    _agent_write(code, 2, BODY2, username)
    with SessionLocal() as db:
        p, d = _d(db, code)
        db.add(QualityReview(project_id=p.id, deliverable_id=d.id, revision=d.revision, status="done",
                             issues=[{"severity": "建议", "location": "第 2 章", "dimension": "表达",
                                      "problem": "措辞", "suggestion": "改", "by": "agent"}], created_by="t"))
        db.commit()
    rows = {s["seq"]: s for s in member.get(_url(code, "review-tier")).json()["sections"]}
    assert rows[1]["baseline_match"] and rows[2]["flagged"] and not rows[2]["baseline_match"]

    _profile(monkeypatch, "sign", outline=OUTLINE)
    assert member.post(_url(code, "review/bulk-pass")).status_code == 409        # 签级走签署链，不批量通过


# ---- 看级、免级不进签署链 ----

@pytest.mark.parametrize("lv", ["glance", "exempt"])
def test_glance_exempt_not_in_sign_chain(team, monkeypatch, lv):  # noqa: F811
    code, member, *_ = team
    _profile(monkeypatch, lv)
    _draft(member, code)
    r = member.post(_url(code, "signoff/submit"), json={})
    assert r.status_code == 409 and "不进签署链" in r.json()["detail"]


# ---- 非成员 404 ----

def test_non_member_404(team):  # noqa: F811
    code, *_ = team
    outsider = create_user(("consultant",))
    with _client(outsider) as c:
        assert c.get(_url(code, "review-tier")).status_code == 404
        assert c.post(_url(code, "review-tier"), json={"level": "sign"}).status_code == 404
        assert c.post(_url(code, "review/bulk-pass")).status_code == 404
        assert c.post(_url(code, "review/pass"), json={"seq": 1}).status_code == 404


# ---- issue 2477：定稿前置“草稿通过自检”，审阅级视图给自检结果 ----
def test_self_check_field_in_view(team):  # noqa: F811
    code, member, *_ = team
    _approve({"review_tier.D4": "review"})
    _draft(member, code)
    sc = member.get(_url(code, "review-tier")).json()["self_check"]
    assert sc["passed"] is False and sc["missing"]                            # 还没评审：不算通过
    with SessionLocal() as db:
        p, d = _d(db, code)
        db.add(QualityReview(project_id=p.id, deliverable_id=d.id, revision=d.revision, status="done",
                             issues=[{"severity": "重要", "location": "第 1 章", "dimension": "口径冲突",
                                      "problem": "人数不一致", "suggestion": "改", "by": "agent"},
                                     {"severity": "建议", "location": "第 2 章", "dimension": "覆盖不足",
                                      "problem": "x", "suggestion": "y", "by": "agent"}],
                             created_by="t"))
        db.commit()
    sc = member.get(_url(code, "review-tier")).json()["self_check"]
    assert sc == {"passed": False, "missing": ["第 1 章 · 口径冲突"]}             # 只列阻断 / 重要，不带问题原文
    with SessionLocal() as db:
        p, d = _d(db, code)
        db.add(QualityReview(project_id=p.id, deliverable_id=d.id, revision=d.revision, status="done",
                             issues=[], created_by="t"))
        db.commit()
    assert member.get(_url(code, "review-tier")).json()["self_check"] == {"passed": True, "missing": []}
    with SessionLocal() as db:
        p, d = _d(db, code)
        d.revision += 1                                                        # 改稿后旧评审不算
        db.commit()
    assert member.get(_url(code, "review-tier")).json()["self_check"]["passed"] is False


@pytest.mark.parametrize("lv", ["glance", "exempt"])
def test_self_check_not_required_below_review(team, monkeypatch, lv):  # noqa: F811
    code, member, *_ = team
    _profile(monkeypatch, lv)
    _draft(member, code)
    assert member.get(_url(code, "review-tier")).json()["self_check"] == {"passed": True, "missing": []}
