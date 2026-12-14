"""六期 G12（#1427）性能预算：造试用机量级的虚拟数据，逐个跑首屏接口，断言耗时、响应字节和 SQL 条数，超出即失败。

只在 PERF_BUDGET=1 时跑（CI 单独的 perf-budget job，PostgreSQL 新库）：要往库里造 34 个项目、上千条记录，
放进普通 pytest 会改变共享库里其他用例看到的数据。本机：PERF_BUDGET=1 pytest -q tests/test_perf_budget.py
（SQLite 也能跑，耗时只作参考）；每个接口的实测值写进 PERF_BUDGET_REPORT 指定的文件（CI 输出到 job 摘要）。

预算来源：docs/全面优化方案.md 第二节总口径（接口 ≤300ms、≤100KB、≤20 条 SQL）与走查 perf 第五节逐接口表。
当前 main 上已知超标的接口（我的任务、本周客户会、组合视图等）先按实测上限加余量登记（注释里写目标值），
#1403、A182 合并后按实测收紧到目标值；预算只许收紧，放宽要在 PR 里说明理由。
耗时取 3 次里最快的一次（去掉首次缓存预热和 runner 抖动），预热请求不计。
"""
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
from app.project import configs

from .conftest import create_user, logged_in_client

pytestmark = pytest.mark.skipif(not os.environ.get("PERF_BUDGET"), reason="性能预算只在 PERF_BUDGET=1 时跑（CI perf-budget job）")

# 试用机量级（12-13 走查实测）：34 个项目、250 张确认卡、知识条目 300（九成已发布）、一个对话 777 条消息
N_PROJECTS, N_CONFIRMATIONS, N_KB, N_MESSAGES = 34, 250, 300, 777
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
    ("/api/portfolio", "lead", 2000, 35, 80),             # 目标 ≤400ms / ≤30KB / ≤60 条；实测约 0.9s / 27KB / 62 条
    (f"/api/projects/{CODE}", "lead", *DEFAULT),
    (f"/api/projects/{CODE}/panorama", "lead", 300, 15, 25),
    (f"/api/projects/{CODE}/pm", "lead", 300, 15, 25),
    (f"/api/projects/{CODE}/kb-line", "lead", 300, 15, 20),
    (f"/api/projects/{CODE}/members", "lead", *DEFAULT),
    ("/api/kb/panorama", "lead", 2500, 10, 10),            # 目标 ≤200ms（R4.1 目录缓存后收紧）；实测约 1.4s
    ("/api/kb/health/overview", "lead", 300, 15, 15),
    ("/api/kb/gaps/board", "lead", 500, 15, 15),           # 目标 ≤300ms
    ("/api/indicators?days=30", "lead", 500, 10, 110),     # 目标 ≤40 条；实测 87 条
]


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
    yield out
    for c in out.values():
        c.__exit__(None, None, None)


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
