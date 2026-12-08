"""六期 B72：需求发现与防刷绿（docs/知识健康口径v3.3.md 第三节“需求发现”、第六节“防刷绿”）——
零命中按摘要哈希 × 产品聚类、同类 ≥3 出“新增槽位提议”卡、处理进审计后不再出；槽位删减 / 降级须知识专家认可，
未认可前快照保留原槽位（不随快照滚动自动转正）。只用合成数据，审计不记检索原文。"""
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app.core import audit
from app.core.db import SessionLocal
from app.kb import demand_discovery as dd
from app.kb import health_snapshot as hs
from app.kb import reconcile as rc
from app.main import app
from app.models import AuditLog, User
from app.models.kb import KbHealthSnapshot
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client

T0 = datetime(2031, 3, 1, tzinfo=timezone.utc)
SNAP_DAY = date(2040, 1, 1)


def _row(sha: str, product: str = "SOC", results: int = 0, stage: str = "", days: int = 0) -> tuple:
    f = {"product": product, **({"stage": stage} if stage else {})}
    return T0 + timedelta(days=days), {"query_sha": sha, "filters": f, "results": results, "source": "user"}


def test_rules_discovery_params():
    r = rc.load_rules()
    assert (r.discovery_days, r.zero_hit_min, r.discovery_weekly_max) == (90, 3, 3)
    with pytest.raises(ValueError, match="discovery"):
        rc.parse_rules({"reconcile": {"version": "r1", "contexts": [{"industry": "银行", "jurisdiction": "CN"}],
                                      "trusted_grades": {"依据": [], "方法": [], "实践": []},
                                      "start_weights": [{"weight": 1}], "discovery": {"zero_hit_min": 0}}}, 90)


def test_cluster_threshold_and_keys():
    rows = [_row("a", stage="D1"), _row("a", days=2), _row("a", stage="D3", days=1),     # SOC × a：3 次 → 提议
            _row("a", product="IRE"), _row("a", product="IRE"),                           # IRE × a：2 次，不够
            _row("b"), _row("b"), _row("b", results=2),                                    # 有结果的不算
            (T0, {"filters": {"product": "SOC"}, "results": 0})]                           # 没有摘要哈希不聚类
    out = dd.cluster(rows, 3)
    assert [(p["product"], p["hits"], p["stages"]) for p in out] == [("SOC", 3, ["D1", "D3"])]
    assert out[0]["first_at"] == T0 and out[0]["last_at"] == T0 + timedelta(days=2)
    assert out[0]["ref_id"] == dd.cluster(rows, 3)[0]["ref_id"] < 2 ** 31                 # 编号稳定、在 int32 内
    assert "query" not in out[0]                                                           # 只有摘要哈希，没有原文


def _search(sha: str, n: int, product: str = "SOC") -> None:
    with SessionLocal() as db:
        for _ in range(n):
            audit.record(db, actor="b72-test", action="kb.search", result="allowed", query_sha=sha,
                         filters={"product": product, "stage": "D2"}, results=0, query_len=12, source="user")


def _expert() -> tuple:
    return create_user(roles=("knowledge_expert",))


def test_proposal_card_and_decision():
    sha = uuid.uuid4().hex
    _search(sha, 3)
    ref = dd.cluster([_row(sha)] * 3, 3)[0]["ref_id"]
    ex = _expert()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == ex[0]))
        cards = [t for t in mt.collect(db, user) if t.kind == "slot_proposal" and "SOC" in t.title]
    assert len(cards) == 1                                       # #905：同产品的提议聚合成一张卡
    c = cards[0]
    assert c.title.startswith("新增槽位提议 · SOC") and c.count >= 1 and c.link == dd.LINK.format(product="SOC")
    assert c.group == "approve" and c.action == "去处理"

    admin = logged_in_client(app, create_user(roles=("knowledge_admin",)))
    expert = logged_in_client(app, ex)
    assert any(p["ref_id"] == ref for p in admin.get("/api/kb/health/discovery").json()["proposals"])
    assert admin.post(f"/api/kb/health/discovery/proposals/{ref}", json={"decision": "accept"}).status_code == 403
    assert expert.post(f"/api/kb/health/discovery/proposals/{ref}", json={"decision": "maybe"}).status_code == 422
    r = expert.post(f"/api/kb/health/discovery/proposals/{ref}", json={"decision": "accept"})
    assert r.status_code == 200 and r.json()["decision"] == "accept"
    assert expert.post(f"/api/kb/health/discovery/proposals/{ref}", json={"decision": "dismiss"}).status_code == 404
    assert all(p["ref_id"] != ref for p in admin.get("/api/kb/health/discovery").json()["proposals"])
    with SessionLocal() as db:
        row = db.scalars(select(AuditLog).where(AuditLog.action == dd.PROPOSAL_ACTION)
                         .order_by(AuditLog.id.desc())).first()
        assert row.result == "accept" and f'"ref_id": {ref}' in row.detail and "query\"" not in row.detail


def test_diff_remove_and_downgrade():
    base = {"SOC:c1:s1": {"checkpoint": "X.A.01.a", "layer": "依据", "need": 2, "required": True},
            "SOC:c1:s2": {"checkpoint": "X.A.01.b", "layer": "方法", "need": 1, "required": False},
            "SOC:c1:s3": {"checkpoint": "X.A.01.c", "layer": "实践", "need": 1, "required": True}}
    cur = {"SOC:c1:s1": {**base["SOC:c1:s1"], "need": 1},                  # need 变少 → 降级
           "SOC:c1:s3": {**base["SOC:c1:s3"], "required": False},          # 必需 → 非必需 → 降级
           "SOC:c1:s4": {"checkpoint": "X.A.02.a", "layer": "依据", "need": 1, "required": True}}   # 新增不用认可
    out = dd.diff(base, cur)
    assert [(c["key"], c["kind"]) for c in out] == [("SOC:c1:s1", "downgrade"), ("SOC:c1:s2", "remove"),
                                                    ("SOC:c1:s3", "downgrade")]
    assert dd.diff(base, {**base, "SOC:c1:s1": {**base["SOC:c1:s1"], "need": 3}}) == []       # 升级不用认可


@pytest.fixture
def _snap():
    yield
    with SessionLocal() as db:
        db.execute(delete(KbHealthSnapshot).where(KbHealthSnapshot.snap_date >= SNAP_DAY))
        db.commit()


def test_slot_removal_needs_expert_approval(_snap):
    gone = f"SOC:SOC.D9:b72-{uuid.uuid4().hex[:6]}"                         # 基线里有、当前配置里没有 → 删减
    with SessionLocal() as db:
        cur = dd.fingerprint(rc.demands())
        base = {**cur, gone: {"checkpoint": "X.A.01.a", "layer": "依据", "need": 1, "required": True}}
        hs.take(db, SNAP_DAY, v33={"rules_version": "r1", "products": {}, "heat": {}, dd.SLOTS_KEY: base})
        pend = [c for c in dd.pending_changes(db) if c["key"] == gone]
        assert len(pend) == 1 and pend[0]["kind"] == "remove"
        assert gone in dd.carry(db)                                          # 未认可：下一份快照仍记原槽位
        ex = _expert()
        user = db.scalar(select(User).where(User.username == ex[0]))
        assert any(t.kind == "slot_change" and t.ref_id == pend[0]["ref_id"] and t.link == f"/kb/card/change?ref={pend[0]['ref_id']}" for t in mt.collect(db, user))
    ref = pend[0]["ref_id"]
    expert = logged_in_client(app, ex)
    admin = logged_in_client(app, create_user(roles=("knowledge_admin",)))
    assert any(c["key"] == gone for c in admin.get("/api/kb/health/discovery").json()["changes"])
    assert admin.post(f"/api/kb/health/discovery/changes/{ref}/approve", json={"reason": "并入上一槽位"}).status_code == 403
    assert expert.post(f"/api/kb/health/discovery/changes/{ref}/approve", json={"reason": "x"}).status_code == 422
    r = expert.post(f"/api/kb/health/discovery/changes/{ref}/approve", json={"reason": "并入上一槽位"})
    assert r.status_code == 200 and r.json()["kind"] == "remove"
    with SessionLocal() as db:
        assert all(c["key"] != gone for c in dd.pending_changes(db))
        assert gone not in dd.carry(db)                                      # 认可后按新配置记
        row = db.scalars(select(AuditLog).where(AuditLog.action == dd.CHANGE_ACTION)
                         .order_by(AuditLog.id.desc())).first()
        assert row.result == "approved" and "并入" not in row.detail and '"reason_len": 6' in row.detail


# ---- #905：只算顾问本人的检索、未限定产品不出提议、每产品每周上限 ----

def test_cluster_only_counts_consultant_searches():
    def row(src, actor="zj-user", product="SOC"):
        at, x = _row("n1", product=product)
        return at, {**x, "source": src, "_actor": actor}
    rows = [row("") for _ in range(9)]                       # 没有来源（Agent、评测、冒烟、旧记录）不算
    rows += [row("user", actor="evalbot") for _ in range(9)]   # 排除的账号不算
    rows += [row("user", product="") for _ in range(9)]        # 未限定产品不出提议
    assert dd.cluster(rows, 3, exclude=frozenset({"evalbot"})) == []
    assert len(dd.cluster(rows + [row("user")] * 3, 3, exclude=frozenset({"evalbot"}))) == 1


def test_weekly_cap_per_product():
    rows = [p for i in range(5) for p in [_row(f"cap{i}")] * (3 + i)]
    out = dd.cap(dd.cluster(rows, 3), decided={}, limit=3)
    assert [p["hits"] for p in out] == [7, 6, 5]              # 每产品最多 3 张，按次数取，其余排队
    assert len(dd.cap(dd.cluster(rows, 3), decided={"SOC": 2}, limit=3)) == 1   # 本周已处理 2 张，只剩 1 个名额


def test_clean_noise_marks_legacy_proposals():
    sha = uuid.uuid4().hex
    with SessionLocal() as db:
        for _ in range(4):                                     # 旧记录：没有来源
            audit.record(db, actor="b72-legacy", action="kb.search", result="allowed", query_sha=sha,
                         filters={"product": "SOC"}, results=0)
        n = dd.clean_noise(db, "ops")
        assert n >= 1
        assert dd.clean_noise(db, "ops") == 0                 # 再跑一次不重复记
        row = db.scalars(select(AuditLog).where(AuditLog.action == dd.PROPOSAL_ACTION, AuditLog.result == "noise")
                         .order_by(AuditLog.id.desc())).first()
        assert row is not None and "query\"" not in row.detail
