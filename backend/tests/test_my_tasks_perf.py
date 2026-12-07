"""#902：试用机知识区约 2400 条、专家到位后“我的任务”超过 180 秒（504）。性能回归：
2000 条待审版本 + 1000 条控制项挂载低置信判断 + 专家档案 + 几千条检索审计 + 在办项目章节引用，多角色用户（知识专家 + 知识管理员 + 咨询业务负责人）
取 summary，SQL 次数不随条目数线性增长、耗时有上限；读路径不写库（派单由写入时 / worker 做）。"""
import json
import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from sqlalchemy import delete, event, select

from app.core import audit
from app.core.db import SessionLocal, utcnow
from app.core.permissions import KNOWLEDGE_EXPERT
from app.kb import control_link
from app.models import (AuditLog, Deliverable, KbExpertProfile, KbItem, KbReview, KbReviewAssignment, KbVersion,
                        Project, User)
from app.models.deliverable import DeliverableSection, SectionVersion
from app.models.rbac import UserRole
from app.project import my_tasks as mt

from .conftest import create_user

N_VERSIONS = 2000
N_SEARCH = 3000
MAX_SECONDS = 3.0
MAX_SQL = 120


def _audit_rows(n: int) -> None:
    """检索审计：零命中，检索词摘要哈希各不相同（不成聚类，不污染其他用例）；按哈希链追加，链校验照常通过。"""
    with SessionLocal() as db:
        prev = db.scalar(select(AuditLog.hash).where(AuditLog.hash.is_not(None))
                         .order_by(AuditLog.id.desc()).limit(1)) or audit.GENESIS_PREV
        for i in range(n):
            d = {"results": 0 if i % 2 else 3, "query_sha": secrets.token_hex(8), "filters": {"product": "SOC"}}
            row = AuditLog(at=utcnow(), actor="perf", project_code="", action="kb.search", result="allowed",
                           detail=json.dumps(d), prev_hash=prev)
            row.hash = audit._row_hash(row)
            prev = row.hash
            db.add(row)
        db.commit()


@pytest.fixture(scope="module")
def big() -> Iterator[User]:
    tag = secrets.token_hex(3).upper()
    with SessionLocal() as db:                       # 前面用例留下的知识专家先停用（取舍卡逐位专家算，人数要可控），用完恢复
        others = list(db.scalars(select(User).join(UserRole, UserRole.user_id == User.id).where(
            UserRole.role_code == "knowledge_expert", User.is_active.is_(True))))
        for u in others:
            u.is_active = False
        other_ids = [u.id for u in others]
        db.commit()
    me = create_user(("knowledge_expert", "knowledge_admin", "project_lead"))[0]
    experts = [create_user(("knowledge_expert",))[0] for _ in range(3)]
    create_user(("knowledge_admin",))
    item_ids: list[int] = []
    code = f"PF-{tag}"
    with SessionLocal() as db:
        for i, u in enumerate([me, *experts]):
            db.add(KbExpertProfile(username=u, products=["SOC"] if i % 2 else ["SOC", "IRE"],
                                   industries=["银行"] if i % 2 else []))
        for i in range(N_VERSIONS):
            item = KbItem(doc_id=f"L2-OPS-SOC-TPL-{tag}{i:05d}", layer="L2", domain="OPS",
                          product="SOC" if i % 3 else "IRE", doc_type="TPL", stage="S3", classification="internal",
                          owner="seed", industries=["银行"] if i % 2 else ["通用"])
            db.add(item)
            db.flush()
            item_ids.append(item.id)
            v = KbVersion(item_id=item.id, version=1, title=f"性能{tag}{i}", body="正文", status="in_review",
                          source_type="public", created_by="seed", submitted_by="seed", submitted_at=utcnow(),
                          batch_key=f"PB{tag}{i // 40}" if i % 4 else "")
            db.add(v)
            db.flush()
            db.add(KbReview(version_id=v.id, reviewer="agent:kb-reviewer", review_role="agent", decision="approve",
                            comment="", findings={"confidence": 0.8}))
            if i % 2:                                # 控制项挂载 Agent 的低置信判断（试用机两万条，待挂载池逐条懒加载）
                db.add(KbReview(version_id=v.id, reviewer=control_link.REVIEWER, review_role=control_link.ROLE,
                                decision="flag", comment="", findings={"candidates": [{"id": "X-1", "confidence": "低"}]}))
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        db.add(p)
        db.flush()
        for d in range(4):
            dl = Deliverable(project_id=p.id, code=f"D{d + 1}", title="交付件", status="drafting")
            db.add(dl)
            db.flush()
            for s in range(10):
                sec = DeliverableSection(deliverable_id=dl.id, seq=s + 1, title="章节", current_version=1,
                                         created_by="seed")
                db.add(sec)
                db.flush()
                refs = [{"ref": f"L2-OPS-SOC-TPL-{tag}{(d * 10 + s) * 7 + k:05d}", "found": True} for k in range(5)]
                db.add(SectionVersion(section_id=sec.id, version=1, body="x", body_sha="0" * 64,
                                      sources={"knowledge": refs}, author="seed"))
        db.commit()
    _audit_rows(N_SEARCH)
    with SessionLocal() as db:
        from app.kb import expert_ux

        expert_ux.assign_pending(db)                 # 派单是写路径（提交审核 / 档案变更 / worker），这里先派好
        db.commit()
        user = db.scalar(select(User).where(User.username == me))
        db.expunge(user)
    yield user
    with SessionLocal() as db:                       # 清掉造的数据，免得后面的用例看到几千张卡
        vids = list(db.scalars(select(KbVersion.id).where(KbVersion.item_id.in_(item_ids))))
        db.execute(delete(KbReviewAssignment).where(KbReviewAssignment.version_id.in_(vids)))
        db.execute(delete(KbReview).where(KbReview.version_id.in_(vids)))
        db.execute(delete(KbVersion).where(KbVersion.id.in_(vids)))
        db.execute(delete(KbItem).where(KbItem.id.in_(item_ids)))
        db.execute(delete(KbExpertProfile).where(KbExpertProfile.username.in_([me, *experts])))
        db.scalar(select(Project).where(Project.code == code)).accepted_on = utcnow().date()
        for u in db.scalars(select(User).where(User.id.in_(other_ids))):
            u.is_active = True
        db.commit()


@contextmanager
def _count_sql(db) -> Iterator[list[str]]:
    stmts: list[str] = []

    def hook(conn, cursor, statement, *args) -> None:
        stmts.append(statement)

    binds = {db.get_bind(), db.get_bind(KbVersion)}
    for b in binds:
        event.listen(b, "before_cursor_execute", hook)
    try:
        yield stmts
    finally:
        for b in binds:
            event.remove(b, "before_cursor_execute", hook)


def test_summary_fast_and_sql_bounded_with_2000_pending(big):
    with SessionLocal() as db:
        user = db.merge(big)
        with _count_sql(db) as stmts:
            t0 = time.perf_counter()
            out = mt.summary(db, user)
            took = time.perf_counter() - t0
    writes = [s for s in stmts if s.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
    print(f"\n#902 summary: {took:.2f}s, {len(stmts)} SQL, {len(writes)} writes, {out['pending']} cards")
    assert out["pending"] > 0
    assert not writes, "读路径不写库"
    assert len(stmts) <= MAX_SQL, f"SQL {len(stmts)} 次"
    assert took < MAX_SECONDS, f"summary {took:.2f}s"


def test_capacity_trade_reuses_routing(big, monkeypatch):
    """试用机 zj2 一次 summary 102 秒里 capacity_trade.tasks 占 86 秒（逐位专家全量重扫待审）：
    同一请求里先出本人清单后，逐位专家算“排不上”只按名取已派好的行，不再随待审条数线性增长。"""
    from app.project import capacity_trade

    with SessionLocal() as db:
        user = db.merge(big)
        sh = mt.Shared(db)
        mt.collect(db, user, routed=True, shared=sh)
        from app.kb import review as rv

        scans, orig = [], rv.required_roles
        monkeypatch.setattr(rv, "required_roles", lambda v: scans.append(v.id) or orig(v))
        with _count_sql(db) as stmts:
            t0 = time.perf_counter()
            capacity_trade.tasks(db, user, sh)
            took = time.perf_counter() - t0
        monkeypatch.setattr(rv, "required_roles", orig)
        per = {u: {(t.kind, t.ref_id) for t in mt.collect_items(db, db.scalar(select(User).where(User.username == u)),
                                                                   routed=True, shared=sh) if t.know_type}
               for u in sh.holders(KNOWLEDGE_EXPERT)}
    print(f"\n#902 capacity_trade.tasks: {took:.3f}s, {len(stmts)} SQL, {len(scans)} 次逐条重扫")
    assert not scans, "逐位专家不再重扫全部待审"
    assert took < 0.5 and len(stmts) <= 40
    owners = [u for u, keys in per.items() for _ in keys]
    assert len(owners) == sum(len(k) for k in per.values()) and len(set().union(*per.values())) == len(owners), \
        "按人分派：每张知识卡只派给一位专家"


def test_group_queue_fast_and_read_only(big):
    with SessionLocal() as db:
        with _count_sql(db) as stmts:
            t0 = time.perf_counter()
            rows = mt.group(db)
            took = time.perf_counter() - t0
    print(f"\n#902 group: {took:.2f}s, {len(stmts)} SQL, {len(rows)} rows")
    assert len(rows) >= N_VERSIONS
    assert not [s for s in stmts if s.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
    assert len(stmts) <= 30 and took < MAX_SECONDS


def test_reads_do_not_write_but_assign_pending_persists(big):
    """派单读路径只读（与落库结果一致）；收回重派（档案撤了）在读路径即时生效，落库由写路径做。"""
    from app.kb import expert_ux

    with SessionLocal() as db:
        amap = expert_ux.assignee_map(db)
        stored = dict(db.execute(select(KbReviewAssignment.version_id, KbReviewAssignment.assignee)).all())
        assert amap and all(stored.get(v) == u for v, u in amap.items())
