"""六期 G12（#1427）性能预算：造试用机量级的虚拟数据，逐个跑首屏接口，断言耗时、响应字节和 SQL 条数，超出即失败。

只在 PERF_BUDGET=1 时跑（CI 单独的 perf-budget job，PostgreSQL 新库）：要往库里造 34 个项目、上千条记录，
放进普通 pytest 会改变共享库里其他用例看到的数据。本机：PERF_BUDGET=1 pytest -q tests/test_perf_budget.py
（SQLite 也能跑，耗时只作参考）；每个接口的实测值写进 PERF_BUDGET_REPORT 指定的文件（CI 输出到 job 摘要）。

预算来源：docs/全面优化方案.md 第二节总口径（接口 ≤300ms、≤100KB、≤20 条 SQL）与走查 perf 第五节逐接口表。
当前 main 上已知超标的接口（我的任务、本周客户会、组合视图等）先按实测上限加余量登记（注释里写目标值），
#1403、A182 合并后按实测收紧到目标值；预算只许收紧，放宽要在 PR 里说明理由。
耗时取 3 次里最快的一次（去掉首次缓存预热和 runner 抖动），预热请求不计。

六期 A251（#1608，总成 2.7 第 6 条）：种子扩到约 50 个项目（每项目 64 检查点要点、7 份部门问卷、22 场次、86 条应收），
另加 test_page_main_p95：页面主接口各跑 20 次取 P95，超过 100ms 即失败；当前已知超标的按实测上限登记在 P95_KNOWN_OVER，
#1652 已清空，只许收紧。
"""
import gc
import os
import time
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import Confirmation, KbItem, KbVersion, Project, ProjectMember, User
from app.models.conversation import Conversation, Message
from app.models.interview import InterviewSchedule
from app.models.research import ResearchAsk, ResearchPoint
from app.models.survey import SurveyPack
from app.project import configs

from .conftest import create_user, logged_in_client

pytestmark = pytest.mark.skipif(not os.environ.get("PERF_BUDGET"), reason="性能预算只在 PERF_BUDGET=1 时跑（CI perf-budget job）")

# 试用机量级（12-13 走查实测）：250 张确认卡、知识条目 300（九成已发布）、一个对话 777 条消息；
# 项目数按总成 2.7 第 6 条取约 50 个（A251），每项目调研数据量见 _seed_research
N_PROJECTS, N_CONFIRMATIONS, N_KB, N_MESSAGES = 50, 250, 300, 777
N_POINTS, N_PACKS, N_SESSIONS, N_ASKS = 64, 7, 22, 86
CODE = "PERF-P00"

# (接口, 账号, 耗时 ms, 字节 KB, SQL 条数)。账号：lead = 业务负责人 + 知识管理员 + 知识专家（看到的最多），cons = 顾问
DEFAULT = (300, 100, 20)   # 总口径
BUDGETS: list[tuple[str, str, int, int, int]] = [
    ("/api/auth/me", "lead", 100, 2, 5),
    ("/api/version", "lead", 50, 1, 2),
    # 目标 ≤250ms / ≤60KB / ≤40 条（#1403 分页后收紧）
    ("/api/my-tasks", "lead", 4000, 400, 150),   # 12-13 实测（SQLite）约 2.0s / 309KB / 115 条
    ("/api/my-tasks", "cons", 300, 60, 40),
    # 目标 ≤150ms / ≤5KB / ≤30 条（逐项目查主计划，A182 批量化后收紧）
    ("/api/my-tasks/meetings", "lead", 1500, 5, 300),   # 实测约 0.6s / 241 条
    ("/api/projects", "lead", 800, 40, 80),
    (f"/api/projects/{CODE}/health", "lead", 300, 2, 40),   # 目标 ≤60ms / ≤15 条
    # A251：项目 34→50 后组合视图按项目线性变大（本机 SQLite 39KB / 78 条），字节预算 35→50KB
    ("/api/portfolio", "lead", 400, 50, 30),              # #1652：D1 章节一次取齐后 26 条（原 78 条）
    (f"/api/projects/{CODE}", "lead", *DEFAULT),
    (f"/api/projects/{CODE}/panorama", "lead", 300, 15, 25),
    (f"/api/projects/{CODE}/pm", "lead", 300, 15, 25),
    (f"/api/projects/{CODE}/kb-line", "lead", 300, 15, 20),
    (f"/api/projects/{CODE}/members", "lead", *DEFAULT),
    # #1821（总成 6.0 第 7 条）：#1652 后 CI 实测 18ms / 7 条，2500ms → 200ms（P95 另由 test_page_main_p95 按 100ms 卡）
    ("/api/kb/panorama", "lead", 200, 10, 10),
    # #2565 加 v10.2 主热图 12 域 × 4 层（grid 约 1.9KB）与“先补这几格”（≤5 行约 1.8KB）后本机实测 16.9KB（焦点行为空），15 → 20KB
    ("/api/kb/health/overview", "lead", 300, 20, 15),
    # #2620 “本体变更”芯片计数接 link_pool（固定几条、不随数据量涨），CI 实测 16 条 SQL，15 → 20
    ("/api/kb/gaps/board", "lead", 300, 15, 20),           # #1821：CI 实测 20ms，500 → 300ms
    # #1844 加 v3.5 成功指标与速度块后实测 10.5KB，10 → 12KB；#2396 读快照后命中时本机实测 8ms / 5 条（原现算 52 条），500ms / 60 条 → 200ms / 10 条
    ("/api/indicators?days=30", "lead", 200, 12, 10),
]


@pytest.fixture(scope="module", autouse=True)
def _prod_ttl():
    """#1652：按生产口径测。conftest 为单测关掉了配置目录指纹限频（STAMP_TTL=0，每次 glob+stat），这里恢复生产值。"""
    from app.products import config as product_config
    from app.services import indicators_snapshot   # #2396：指标看板读快照，按生产兜底时长测

    old, product_config.STAMP_TTL = product_config.STAMP_TTL, 3.0
    old_snap, indicators_snapshot.SNAPSHOT_TTL = indicators_snapshot.SNAPSHOT_TTL, 600.0
    yield
    product_config.STAMP_TTL = old
    indicators_snapshot.SNAPSHOT_TTL = old_snap


@pytest.fixture(scope="module")
def clients():
    lead = create_user(("project_lead", "knowledge_admin", "knowledge_expert"), username="perf-lead")
    cons = create_user(("consultant",), username="perf-cons")
    with SessionLocal() as db:
        manager = db.scalar(select(User).where(User.username == "perf-lead"))
        consultant = db.scalar(select(User).where(User.username == "perf-cons"))
        for i in range(N_PROJECTS):
            p = configs.create(db, actor="perf-lead", code=f"PERF-P{i:02d}", tier="standard", manager=manager,
                               product="SOC", industry="银行")
            db.add(ProjectMember(project_id=p.id, user_id=consultant.id, project_role="member", added_by="perf"))
        db.commit()
        pids = list(db.scalars(select(Project.id).where(Project.code.like("PERF-P%"))))
        for pid in pids:
            _seed_research(db, pid)
        db.commit()
        db.add_all(Confirmation(project_id=pids[i % len(pids)], kind="范围确认", title=f"确认{i}", agent="perf", status="open")
                   for i in range(N_CONFIRMATIONS))
        db.commit()
    with SessionLocal() as db:   # 知识区（分库时落在知识库）
        for i in range(N_KB):
            it = KbItem(doc_id=f"L2-OPS-SOC-TPL-P{i:05d}", layer="L2", domain="OPS", product="SOC", doc_type="TPL", stage="S3",
                        classification="internal", owner="perf", industries=["通用"])
            db.add(it)
            db.flush()
            st = "in_review" if i % 10 == 0 else "published"
            v = KbVersion(item_id=it.id, version=1, title=f"预算条目{i}", body="安全管理正文" * 300, status=st,
                          source_type="public", created_by="perf", submitted_at=utcnow() - timedelta(days=3),
                          published_at=utcnow() - timedelta(days=3) if st == "published" else None)
            db.add(v)
            db.flush()
            if st == "published":
                it.current_version_id = v.id
        db.commit()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == CODE))
        consultant = db.scalar(select(User).where(User.username == "perf-cons"))
        c = Conversation(project_id=p.id, user_id=consultant.id, agent_code="consultant-lead", prompt_version="1")
        db.add(c)
        db.flush()
        refs = [{"doc_id": f"L2-OPS-SOC-TPL-P{k:05d}", "title": "t", "heading": "h", "layer": "L2", "citation": "c"} for k in range(3)]
        db.add_all(Message(conversation_id=c.id, role="assistant", content="答" * 600, kb_refs=refs) for _ in range(N_MESSAGES))
        db.commit()
    out = {"lead": logged_in_client(app, lead), "cons": logged_in_client(app, cons)}
    # #1652：按生产口径测。生产进程在 lifespan 启动后冻结 GC（app/main.py），此后堆里只有长寿对象；
    # 本模块是先起应用再造上千条种子，造数据留下的测试对象不在生产进程里，不冻结的话第 2 代回收反复扫它们，
    # P95 被尖刺拉高（CI 实测 kb/panorama 最快 43ms、P95 104ms）。造完数据后冻结一次，退出时 lifespan 会解冻。
    gc.collect()
    gc.freeze()
    yield out
    for c in out.values():
        c.__exit__(None, None, None)


def _seed_research(db, pid: int) -> None:
    """每项目 64 检查点要点、7 份部门问卷、22 场次、86 条应收（虚拟数据，不含任何客户信息）。"""
    db.add_all(ResearchPoint(project_id=pid, code=f"I-{i // 8:02d}-{i % 8:02d}", statement=f"制度已发布第{i}条",
                             checkpoint=f"CP-{i:03d}", dept=f"部门{i % 7}", evidence_state=("said", "evidenced", "verified")[i % 3],
                             status="confirmed" if i % 2 else "draft") for i in range(N_POINTS))
    db.add_all(SurveyPack(project_id=pid, code=f"P-{i + 1:02d}", pack_hash=f"{i:064x}", tier="standard",
                          qids=[f"SOC-PERF-{q:03d}" for q in range(1, 31)], created_by="perf") for i in range(N_PACKS))
    sessions = [{"id": i + 1, "title": f"场次{i + 1}", "dept": f"部门{i % 7}", "role": f"岗位{i % 7}",
                 "day": i // 6 + 1, "slot": i % 6}
                for i in range(N_SESSIONS)]
    db.add(InterviewSchedule(project_id=pid, auto=sessions, sessions=sessions, status="confirmed"))
    db.add_all(ResearchAsk(project_id=pid, code=f"Z-{i + 1:02d}", checkpoint=f"CP-{i % N_POINTS:03d}", dept=f"部门{i % 7}",
                           kind="evidence", text=f"请提供第{i}项材料", origin="matrix",
                           status="closed" if i % 3 == 0 else "open") for i in range(N_ASKS))


REPORT: list[str] = []


@pytest.fixture(scope="module", autouse=True)
def _report():
    yield
    path = os.environ.get("PERF_BUDGET_REPORT")
    if path and REPORT:
        head = "| 接口 | 账号 | 耗时 ms（预算） | 字节 KB（预算） | SQL（预算） | 结果 |\n|---|---|---|---|---|---|\n"
        Path(path).write_text("## 性能预算（六期 G12）\n\n" + head + "\n".join(REPORT) + "\n", encoding="utf-8")


@pytest.mark.parametrize(("path", "who", "ms", "kb", "sql"), BUDGETS, ids=[f"{w}:{p}" for p, w, *_ in BUDGETS])
def test_first_screen_budget(clients, count_sql, path, who, ms, kb, sql):
    c = clients[who]
    assert c.get(path).status_code == 200   # 预热：首次的目录 / 配置缓存不计
    times, size, n = [], 0, 0
    for _ in range(3):
        with count_sql() as stmts:
            t = time.perf_counter()
            r = c.get(path)
            times.append((time.perf_counter() - t) * 1000)
        assert r.status_code == 200, r.text[:200]
        size, n = len(r.content), len(stmts)
    took = min(times)
    over = [f"耗时 {took:.0f}ms > {ms}ms"] * (took > ms) + [f"字节 {size / 1024:.1f}KB > {kb}KB"] * (size > kb * 1024) \
        + [f"SQL {n} 条 > {sql} 条"] * (n > sql)
    REPORT.append(f"| `{path}` | {who} | {took:.0f}（{ms}） | {size / 1024:.1f}（{kb}） | {n}（{sql}） | {'超出' if over else '通过'} |")
    assert not over, f"{path}（{who}）超出性能预算：{'；'.join(over)}"


# 六期 A251（#1608，总成 2.7 第 6 条）：页面主接口服务端 P95 ≤100ms。跑 20 次取 P95（第 19 快的一次），预热不计。
# #2394：首轮超标再测一轮取较小者（CI 负载偶发），预算不变
P95_MS, P95_RUNS = 100, 20
R = f"/api/projects/{CODE}/research"
PAGE_MAIN: list[tuple[str, str]] = [
    ("/api/auth/me", "lead"),
    ("/api/my-tasks", "cons"),
    ("/api/my-tasks", "lead"),
    ("/api/projects", "lead"),
    ("/api/portfolio", "lead"),
    (f"/api/projects/{CODE}", "lead"),
    (f"/api/projects/{CODE}/panorama", "lead"),
    (f"/api/projects/{CODE}/health", "lead"),
    (f"/api/projects/{CODE}/pm", "lead"),
    (f"{R}/sessions", "lead"),
    (f"{R}/points", "lead"),
    (f"{R}/matrix", "lead"),
    (f"{R}/asks", "lead"),
    (f"{R}/daily", "lead"),
    (f"/api/projects/{CODE}/survey/packs", "lead"),
    ("/api/kb/panorama", "lead"),
    ("/api/kb/health/overview", "lead"),
    ("/api/kb/gaps/board", "lead"),   # #1821：缺口看板也进 P95 门禁
    ("/api/indicators?days=30", "lead"),
]
# 已知超标登记（只许收紧）。#1652 清空：GC 冻结（第 2 代回收尖刺 170～270ms）、组合视图 D1 章节一次取齐（78 → 26 条 SQL）、
# 对账需求与规则按配置指纹复用后，五个接口都回到 100ms 以内；以后新增超标须在 PR 里说明理由
P95_KNOWN_OVER: dict[tuple[str, str], int] = {}


def _p95(c, path: str) -> float:
    times = []
    for _ in range(P95_RUNS):
        t = time.perf_counter()
        r = c.get(path)
        times.append((time.perf_counter() - t) * 1000)
        assert r.status_code == 200, r.text[:200]
    return sorted(times)[int(P95_RUNS * 0.95) - 1]


@pytest.mark.parametrize(("path", "who"), PAGE_MAIN, ids=[f"{w}:{p}" for p, w in PAGE_MAIN])
def test_page_main_p95(clients, path, who):
    c = clients[who]
    assert c.get(path).status_code == 200   # 预热
    limit = P95_KNOWN_OVER.get((path, who), P95_MS)
    p95 = _p95(c, path)
    if p95 > limit:   # #2394：CI 共享机负载尖刺偶发超标，重测一轮；预算不放宽，两轮都超才算超标
        p95 = min(p95, _p95(c, path))
    REPORT.append(f"| `{path}` P95 | {who} | {p95:.0f}（{limit}，目标 {P95_MS}） | - | - | {'超出' if p95 > limit else '通过'} |")
    assert p95 <= limit, f"{path}（{who}）页面主接口 P95 {p95:.0f}ms > {limit}ms（总成 2.7：目标 ≤{P95_MS}ms）"


def test_indicators_slim(clients):
    """#2290：指标看板响应按当前全部行业格 ≤10KB（12KB 预算不动，给后续加格留余量）；每多一个格子另给 100 字节。"""
    r = clients["lead"].get("/api/indicators?days=30")
    extra = max(0, len(r.json()["v4"]["grids"]) - 8) * 100
    assert len(r.content) <= 10 * 1024 + extra, f"/api/indicators {len(r.content)} 字节 > {10 * 1024 + extra}"
