"""#902：试用机知识区约 2400 条、专家到位后“我的任务”超过 180 秒（504）。性能回归：
2000 条待审版本 + 1000 条控制项挂载低置信判断 + 专家档案 + 几千条检索审计 + 在办项目章节引用，多角色用户（知识专家 + 知识管理员 + 咨询业务负责人）
取 summary，SQL 次数不随条目数线性增长、耗时有上限；读路径不写库（派单由写入时 / worker 做）。"""
import json
import os
import secrets
import time
import traceback
from collections import Counter
from datetime import timedelta
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from sqlalchemy import delete, event, select, update

from app.core import audit
from app.core.db import SessionLocal, utcnow
from app.kb import control_link
from app.kb.ingest_run import WITHDRAWN
from app.models import (AuditLog, Deliverable, KbExpertProfile, KbItem, KbReview, KbReviewAssignment, KbVersion,
                        Project, TaskItem, User)
from app.models.deliverable import DeliverableSection, SectionVersion
from app.models.rbac import UserRole
from app.project import my_tasks as mt

from .conftest import create_user

N_VERSIONS = 2000
N_SEARCH = 3000
N_LATE = 120   # #1234 K2：其中一批超 7 天，超期汇总卡出明细（CI 前面用例留下的老版本也会进这张卡）
MAX_SECONDS = 5.0   # 耗时只防退化（CI 负载会抖）；不随条目线性增长靠 MAX_SQL 卡
MAX_SQL = 200   # 常数预算：#1237 G2 客户要求卡与超期升级卡约 2 条；#1234 K2 卡内处理六个 PR 与 #1238 审批门每个再加 3～4 条（CI PG 168～169，与条目数无关），一次放到 200 免得各 PR 在本行冲突；工作项1150 公司模板审批卡与归档候选批卡再加约 8 条（CI PG 163）；A143 质量事件遏制超时卡加 4 条（SQLite 87→91，CI PG 120→124）；F2 先行启动确认卡再加约 6 条（CI PG 136）；合 main 后 A175 季度评审卡再加约 13 条（CI PG 149），不随条目数增长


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
                          source_type="public", created_by="seed", submitted_by="seed", submitted_at=utcnow() - timedelta(days=10 if i < N_LATE else 0),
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


_CALLERS: dict[str, str] = {}   # 语句 → 最后一次发出它的平台代码调用点


def _top_sql(stmts: list[str], n: int = 6) -> list[tuple[str, int, str]]:
    """超预算时在失败信息里列出重复最多的语句，CI 上直接看出是哪条 N+1（前面用例留下的数据本机不易复现）。"""
    top = Counter(stmts).most_common(n)
    return [(" ".join(s.split())[:100], k, _CALLERS.get(s, "")) for s, k in top]   # type: ignore[misc]


def _app_caller() -> str:
    """建 ORM 实例的平台代码调用点（最内两层 app 帧）。"""
    frames = [f for f in traceback.extract_stack() if f"{os.sep}app{os.sep}" in f.filename and "site-packages" not in f.filename]
    return " <- ".join(f"{f.filename.rsplit(os.sep + 'app' + os.sep, 1)[-1]}:{f.lineno}" for f in frames[-2:][::-1])


@contextmanager
def _count_sql(db) -> Iterator[list[str]]:
    stmts: list[str] = []

    def hook(conn, cursor, statement, *args) -> None:
        stmts.append(statement)
        _CALLERS[statement] = _app_caller()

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
    writes = [s for s in stmts if s.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
              and "task_items" not in s and "task_table_versions" not in s]   # 六期 A195：冷读只补写待办表
    print(f"\n#902 summary: {took:.2f}s, {len(stmts)} SQL, {len(writes)} writes, {out['pending']} cards")
    assert out["pending"] > 0
    assert not writes, "读路径不写业务表"
    assert len(stmts) <= MAX_SQL, f"SQL {len(stmts)} 次，重复最多的：{_top_sql(stmts)}"
    assert took < MAX_SECONDS, f"summary {took:.2f}s"


def test_warm_summary_reads_task_table_only(big):
    """六期 A195（#1439）：待办表算好后，summary 只查表——不写库、≤20 条 SQL、与数据量无关（2000 条待审照样）。"""
    with SessionLocal() as db:
        user = db.merge(big)
        cold = mt.summary(db, user)
        with _count_sql(db) as stmts:
            t0 = time.perf_counter()
            out = mt.summary(db, user)
            took = time.perf_counter() - t0
    writes = [s for s in stmts if s.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
    print(f"\nA195 warm summary: {took * 1000:.0f}ms, {len(stmts)} SQL, {out['pending']} cards")
    assert not writes, writes
    assert len(stmts) <= 20, f"SQL {len(stmts)} 次：{_top_sql(stmts)}"
    assert out["pending"] == cold["pending"] and [t.ref_id for t in out["tasks"]] == [t.ref_id for t in cold["tasks"]]
    assert took < 1.0, f"热读 {took:.2f}s"   # 验收 ≤300ms；CI 负载会抖，断言留余量，实测写进 PR


def test_capacity_trade_reuses_routing(big):
    """试用机 zj2 一次 summary 102 秒里 capacity_trade.tasks 占 86 秒（逐位专家全量重扫待审）：
    shared_reads 内逐位专家算“排不上”，SQL 次数与耗时不随专家数 × 待审条数线性增长。"""
    from app.project import capacity_trade

    with SessionLocal() as db:
        user = db.merge(big)
        with _count_sql(db) as stmts:
            t0 = time.perf_counter()
            capacity_trade.tasks(db, user)
            took = time.perf_counter() - t0
    print(f"\n#902 capacity_trade.tasks: {took:.3f}s, {len(stmts)} SQL")
    assert took < MAX_SECONDS and len(stmts) <= MAX_SQL * 2


def test_group_queue_fast_and_read_only(big):
    with SessionLocal() as db:
        with _count_sql(db) as stmts:
            t0 = time.perf_counter()
            rows = mt.group(db)
            took = time.perf_counter() - t0
    print(f"\n#902 group: {took:.2f}s, {len(stmts)} SQL, {len(rows)} rows")
    assert len(rows) >= N_VERSIONS
    assert not [s for s in stmts if s.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
    # 全量套件里其他测试残留数据使行数 >4000，selectin 按 500 主键分批，CI 实测 35 次；N+1 会是上千次
    assert len(stmts) <= 40 and took < MAX_SECONDS


def test_reads_do_not_write_but_assign_pending_persists(big):
    """派单读路径只读（与落库结果一致）；收回重派（档案撤了）在读路径即时生效，落库由写路径做。"""
    from app.kb import expert_ux

    with SessionLocal() as db:
        amap = expert_ux.assignee_map(db)
        stored = dict(db.execute(select(KbReviewAssignment.version_id, KbReviewAssignment.assignee)).all())
        assert amap and all(stored.get(v) == u for v, u in amap.items())


def test_summary_and_group_skip_body_and_read_pending_once(big):
    """#1403：试用机“我的任务”30 秒——整表读版本不带知识正文（限条数的小查询不管）；待审版本一次请求只读一次（待审路由、派单、全组共用）。"""
    with SessionLocal() as db:
        user = db.merge(big)
        for fn in (lambda: mt.summary(db, user), lambda: mt.group(db)):
            with _count_sql(db) as stmts:
                fn()
            assert not [s for s in stmts if "kb_versions.body" in s and "LIMIT" not in s], "整表读待审 / 已发布不带正文"
            pending = [s for s in stmts if s.startswith("SELECT kb_versions.id")
                       and " ".join(s.split()).endswith(("FROM kb_versions WHERE kb_versions.status = ?",
                                                        "FROM kb_versions WHERE kb_versions.status = ?)"))]   # 整表读待审版本
            assert len(pending) <= 1, pending


def test_summary_and_group_build_no_orm_rows_per_version(big):
    """#1403 第二批：放大一档 1.2 万版本逐行建 ORM 实例（含条目、审核记录）占 summary / 全组大头。
    整表读的待审、抽检、复审一律用只读行，ORM 实例只剩限条数的小查询（超期明细最多 OVERDUE_ROWS 条）。"""
    from app.models import KbReview

    loaded: list[object] = []

    def hook(target, context) -> None:
        loaded.append(f"{type(target).__name__}@{_app_caller()}")

    with SessionLocal() as db:
        user = db.merge(big)
        for fn in (lambda: mt.summary(db, user), lambda: mt.group(db)):
            for m in (KbVersion, KbItem, KbReview):
                event.listen(m, "load", hook)
            try:
                loaded.clear()
                fn()
            finally:
                for m in (KbVersion, KbItem, KbReview):
                    event.remove(m, "load", hook)
            assert not loaded, f"建了 {len(loaded)} 个 ORM 实例：{Counter(loaded).most_common(5)}"


def test_summary_sql_not_growing_with_experts(big):
    """#1403：负责人取舍卡逐位专家收集待办，原来每位专家另查角色、项目、派单缺口、投料草稿、投毒卡角色 5 条；
    改为一次读齐后，知识专家人数增加时 summary 的 SQL 条数不变（试用机剖析首要 N+1）。"""
    def count() -> int:
        with SessionLocal() as db:
            user = db.merge(big)
            db.execute(delete(TaskItem).where(TaskItem.user_id == user.id))   # 六期 A195：比的是重算一遍的条数
            db.commit()
            with _count_sql(db) as stmts:
                mt.summary(db, user)
        return len(stmts)

    before = count()
    for _ in range(4):
        create_user(("knowledge_expert",))
    for _ in range(4):                               # 兼知识管理员的专家：投毒、去标识、入库报警也只读一次
        create_user(("knowledge_expert", "knowledge_admin"))
    assert count() <= before, "SQL 条数随专家人数增长"


def test_group_api_limited_with_total(big):
    """#1403：全组表默认只给前 200 条并给总数（放大一档 1.8 万行）；各类计数按全部。"""
    from app.main import app

    from .conftest import logged_in_client

    c = logged_in_client(app, create_user(("knowledge_admin",)))
    r = c.get("/api/my-tasks/group").json()
    assert len(r["rows"]) == 200 and r["limit"] == 200 and r["total"] >= N_VERSIONS
    assert sum(r["kinds"].values()) == r["total"]
    assert len(c.get("/api/my-tasks/group?limit=5").json()["rows"]) == 5
    assert c.get("/api/my-tasks/group?limit=0").status_code == 422
    c.close()


def test_split_parts_carry_detail_rows_once():
    """#1403：试用机 /api/my-tasks 2.6MB——超期汇总卡拆成几十份，每份都带 100 行明细。明细只随第 1 份下发。"""
    rows = [{"kind": "kb_content", "kind_name": "待内容审核", "title": f"t{i}", "assignee": "", "days": 9} for i in range(50)]
    t = mt.Task(kind="kb_overdue", ref_id=0, title="知识待办超 7 天未处理 600 条", link="/kb/card/overdue", count=600, items=rows)
    parts = mt.split_long([t])
    assert len(parts) > 1
    assert parts[0].items == rows and all(p.items == [] for p in parts[1:])


def test_capacity_trade_skips_card_fields(big, monkeypatch):
    """#1403：负责人取舍卡逐位专家只算排不上的卡数与工时，知识卡不组装预填字段（放大一档每位专家上万张）。"""
    from app.project import capacity_trade

    calls: list[str] = []
    real = mt._field
    monkeypatch.setattr(mt, "_field", lambda name, *a, **k: calls.append(name) or real(name, *a, **k))
    with SessionLocal() as db:
        capacity_trade.pending(db)
    assert not [c for c in calls if c in dict(mt.KB_FIELDS)], "取舍卡给知识卡组装了预填字段"


def test_summary_sql_not_growing_with_deid_uploads(big):
    """#1403：全量套件残留几十份去标识待确认投料时 summary 210 条 SQL——每份投料另查一次最近报告。改为一次读齐。"""
    from app.models import KbDeidReport, KbUpload

    def count() -> int:
        with SessionLocal() as db:
            user = db.merge(big)
            db.execute(delete(TaskItem).where(TaskItem.user_id == user.id))   # 六期 A195：比的是重算一遍的条数
            db.commit()
            with _count_sql(db) as stmts:
                mt.summary(db, user)
        return len(stmts)

    before = count()
    with SessionLocal() as db:
        ups = [KbUpload(object_key=f"perf1403/{secrets.token_hex(6)}", filename="x.md", sha256="0" * 64,
                        status="deid_pending", uploaded_by="perf") for _ in range(6)]
        db.add_all(ups)
        db.flush()
        ids = [u.id for u in ups]
        db.add_all([KbDeidReport(upload_id=i, status="pending", created_by="perf") for i in ids])
        db.commit()
    try:
        assert count() <= before + 2, "SQL 条数随去标识待确认份数增长"
    finally:
        with SessionLocal() as db:
            db.execute(delete(KbDeidReport).where(KbDeidReport.upload_id.in_(ids)))
            db.execute(delete(KbUpload).where(KbUpload.id.in_(ids)))
            db.commit()


def test_brief_drops_card_detail(big):
    """#1403 计数参数：左栏、抽屉、驾驶舱用 ?brief=true，条目与计数同完整版，不带预填字段、知识卡 5 项、超期明细。"""
    from app.main import app

    from .conftest import logged_in_client

    c = logged_in_client(app, create_user(("knowledge_expert", "knowledge_admin", "project_lead")))
    full = c.get("/api/my-tasks").json()
    r = c.get("/api/my-tasks?brief=true")
    c.close()
    brief = r.json()
    assert r.status_code == 200 and brief["pending"] == full["pending"]
    assert [(t["kind"], t["ref_id"], t["refs"]) for t in brief["tasks"]] == [(t["kind"], t["ref_id"], t["refs"]) for t in full["tasks"]]
    assert any(t["card"] or t["fields"] or t["items"] for t in full["tasks"])
    assert all(not (t["card"] or t["fields"] or t["items"]) for t in brief["tasks"])
    assert len(r.content) < len(json.dumps(full, ensure_ascii=False).encode())


def test_summary_no_orm_rows_for_link_pool_and_ingest_exceptions(big):
    """#1403 CI 全量：前面用例留下的待挂载池条目（当前版本带低置信挂载判断）与入库例外（src- 待审版本）
    使 summary 逐条建 ORM、懒加载条目与审核记录（SQL 202、ORM 291）。改为只取列后条数不随这两类条目增长。"""
    tag = secrets.token_hex(3).upper()

    def measure() -> tuple[int, list[str]]:
        loaded: list[str] = []

        def hook(target, context) -> None:
            loaded.append(f"{type(target).__name__}@{_app_caller()}")

        with SessionLocal() as db:
            user = db.merge(big)
            for m in (KbVersion, KbItem, KbReview):
                event.listen(m, "load", hook)
            try:
                with _count_sql(db) as stmts:
                    mt.summary(db, user)
            finally:
                for m in (KbVersion, KbItem, KbReview):
                    event.remove(m, "load", hook)
        return len(stmts), loaded

    before, _ = measure()
    ids: list[int] = []
    with SessionLocal() as db:
        for i in range(30):
            item = KbItem(doc_id=f"L2-OPS-SOC-TPL-LP{tag}{i:03d}", layer="L2", domain="OPS", product="SOC", doc_type="TPL",
                          stage="S3", classification="internal", owner="seed", industries=["通用"],
                          import_key=f"src-{tag}-{i}" if i % 2 else None)
            db.add(item)
            db.flush()
            ids.append(item.id)
            v = KbVersion(item_id=item.id, version=1, title=f"遗留{tag}{i}", body="正文",
                          status="in_review" if i % 2 else "published", source_type="public", created_by="seed",
                          submitted_by="seed", submitted_at=utcnow(), candidate_result=WITHDRAWN if i % 4 == 1 else "")
            db.add(v)
            db.flush()
            if not i % 2:                            # 待挂载池：当前版本 + 低置信挂载判断
                item.current_version_id = v.id
                db.add(KbReview(version_id=v.id, reviewer=control_link.REVIEWER, review_role=control_link.ROLE,
                                decision="flag", comment="", findings={"candidates": [{"id": "X-1", "confidence": "低"}]}))
        db.commit()
    try:
        after, loaded = measure()
        assert not loaded, f"建了 {len(loaded)} 个 ORM 实例：{Counter(loaded).most_common(5)}"
        assert after <= before + 2, f"SQL {before}→{after}"
    finally:
        with SessionLocal() as db:
            vids = list(db.scalars(select(KbVersion.id).where(KbVersion.item_id.in_(ids))))
            db.execute(update(KbItem).where(KbItem.id.in_(ids)).values(current_version_id=None))
            db.execute(delete(KbReview).where(KbReview.version_id.in_(vids)))
            db.execute(delete(KbVersion).where(KbVersion.id.in_(vids)))
            db.execute(delete(KbItem).where(KbItem.id.in_(ids)))
            db.commit()
