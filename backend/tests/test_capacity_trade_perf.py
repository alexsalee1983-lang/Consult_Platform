"""#982：负责人的取舍卡要看每位知识专家排不排得满；逐位专家收集待办时，每条待审 / 抽检 / 复审版本的
作者、待办角色和轮转人与看的人无关，一次请求只算一次（专家数 × 待办数 → 待办数），结果与逐位单独收集一致。"""
import secrets

import pytest
from sqlalchemy import select, update

from app.core.db import SessionLocal
from app.main import app
from app.kb import review as rv
from app.core.permissions import KNOWLEDGE_EXPERT
from app.models import KbItem, KbVersion, User
from app.project import capacity_trade as ct
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client

EXPERTS, VERSIONS = 40, 400


@pytest.fixture(autouse=True)
def _cleanup():
    """测试库全程共用：造的待审版本（改为已退回、条目下线）和专家（停用）用完即清，不留给后面按页取待审队列、按人轮转的测试。"""
    _SEEDED.clear()
    _EXPERTS.clear()
    yield
    with SessionLocal() as db:
        ids = list(db.scalars(select(KbItem.id).where(KbItem.doc_id.in_(_SEEDED))))
        db.execute(update(KbVersion).where(KbVersion.item_id.in_(ids)).values(status="rejected"))
        db.execute(update(KbItem).where(KbItem.id.in_(ids)).values(retired=True))
        db.execute(update(User).where(User.username.in_(_EXPERTS)).values(is_active=False))
        db.commit()


_SEEDED: list[str] = []
_EXPERTS: list[str] = []


def _expert() -> None:
    _EXPERTS.append(create_user(("knowledge_expert",))[0])


def _seed_in_review(n: int) -> list[str]:
    docs = _SEEDED
    with SessionLocal() as db:
        for _ in range(n):
            item = KbItem(doc_id=f"KB-PRF{secrets.token_hex(4)}", layer="L2", domain="OPS", product="SOC",
                          doc_type="MTD", stage="通用")
            db.add(item)
            db.flush()
            docs.append(item.doc_id)
            db.add(KbVersion(item_id=item.id, version=1, status="in_review", title="虚拟方法", body="x",
                             source_type="expert", created_by="importer", submitted_by="importer"))
        db.commit()
    return docs


def test_pending_routes_each_version_once(monkeypatch):
    for _ in range(EXPERTS):
        _expert()
    _seed_in_review(VERSIONS)
    lead = create_user(("project_lead",))
    calls = {"n": 0}
    orig = rv.required_roles

    def counted(*a, **k):
        calls["n"] += 1
        return orig(*a, **k)
    monkeypatch.setattr(rv, "required_roles", counted)
    with logged_in_client(app, lead) as c:
        r = c.get("/api/my-tasks")
    assert r.status_code == 200
    assert not [t for t in r.json()["tasks"] if t["kind"] == ct.KIND]   # 没有人排满（每人约 10 张，远低于 16 小时）
    assert calls["n"] <= VERSIONS * 4, calls              # 一次请求里取舍卡算几遍、每遍只扫一次；原来 40 位专家各扫一遍


def test_shared_routes_same_cards_as_each_alone(monkeypatch):
    """共用一次路由，与逐位专家各自单独收集的取舍卡一致（被在办项目引用的待审条目照样出卡）。"""
    for _ in range(4):
        _expert()
    docs = _seed_in_review(12)
    monkeypatch.setattr(mt, "_live_usage", lambda db: {d: ({1, 2}, {7}) for d in docs})
    monkeypatch.setattr(ct, "_week_minutes", lambda: 0)          # 一张都装不下：派到被引用条目的人都要取舍
    with SessionLocal() as db:
        got = [(p["expert"].id, p["cards"], p["minutes"], p["projects"]) for p in ct.pending(db)]
        alone, done = [], ct._decided(db)                 # 共用库里别的测试本周已取舍的专家，pending 照规则跳过
        for u in db.scalars(select(User).where(User.username.in_(mt.holders(db, KNOWLEDGE_EXPERT))).order_by(User.id)):
            if u.id in done:
                continue
            over = [t for t in ct.overflow(mt.rank(mt.collect(db, u, routed=True), mt.weights()), 0) if ct.affects(t)]
            if over:
                alone.append((u.id, sum(t.count for t in over), sum(t.minutes for t in over),
                              len({p for t in over for p in t.projects})))
    assert got == alone
    assert len(got) >= 2                                  # 轮转确实分到了不止一位专家
