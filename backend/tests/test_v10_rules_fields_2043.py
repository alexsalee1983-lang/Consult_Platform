"""issue 2043：v10 对齐管理规则组后端补字段——护栏样本、基线候选、模板取值示例、示例项目、接口 p95。
只用虚拟客户与虚拟条目；不调外部模型。"""
import secrets
import time

import pytest
from sqlalchemy import delete

from app.core import metrics
from app.core.db import SessionLocal
from app.kb import autopublish
from app.main import app
from app.models import KbItem, KbVersion, RuntimeConfigItem, RuntimeConfigVersion
from app.services import owner_gate, runtime_config

from .conftest import create_user, logged_in_client
from .test_doc_templates import mem  # noqa: F401  公司模板索引放内存


def _get(roles, url: str):
    c = logged_in_client(app, create_user(roles))
    try:
        r = c.get(url)
        assert r.status_code == 200, r.text
        return r.json()
    finally:
        c.__exit__(None, None, None)


# ---- 护栏样本 ----

def _sampled(batch: str, states: list[str]) -> None:
    with SessionLocal() as db:
        for s in states:
            item = KbItem(doc_id=f"KB-G43{secrets.token_hex(4)}", layer="L1", domain="OPS", product="SOC",
                          doc_type="REG", stage="通用")
            db.add(item)
            db.flush()
            db.add(KbVersion(item_id=item.id, version=1, status="published", title="日志留存（虚拟）",
                             body="## 要求\n\n日志留存不少于六个月（虚拟示范）。", source_type="public",
                             deid_status="not_needed", auto_review=autopublish.PLATFORM, sample_state=s,
                             batch_key=batch))
        db.commit()


def test_guard_samples_by_batch_oldest_first() -> None:
    b1, b2 = f"g43a{secrets.token_hex(3)}", f"g43b{secrets.token_hex(3)}"
    _sampled(b1, ["passed"] * 9 + ["failed"])
    _sampled(b2, ["passed", "failed", "failed", "passed"])
    with SessionLocal() as db:
        xs = autopublish.guard_samples(db)
    assert len(xs) <= 20
    assert xs[-1] == {"batch": b2, "checked": 4, "failed": 2, "fail_pct": 50.0}
    assert xs[-2] == {"batch": b1, "checked": 10, "failed": 1, "fail_pct": 10.0}
    body = _get(("knowledge_admin",), "/api/settings/rules")
    assert body["guard_samples"][-1]["batch"] == b2 and set(body["guard_samples"][-1]) == {"batch", "checked", "failed",
                                                                                           "fail_pct"}


# ---- 产品基线候选 ----

@pytest.fixture()
def _clean_cards():
    def wipe():
        with SessionLocal() as db:
            db.execute(delete(RuntimeConfigItem))
            db.execute(delete(RuntimeConfigVersion))
            db.commit()
        runtime_config.reset_process_state()

    wipe()
    yield
    wipe()


def test_baseline_candidate_counts_pending_cards(_clean_cards) -> None:
    with SessionLocal() as db:
        for i, kind in enumerate(("题库", "提纲题", "资料清单")):
            owner_gate.propose_template(db, "u_km", f"s2043{i}", {"target": "DSM", "trigger": "项目里改过", "kind": kind,
                                                                 "draft": "虚拟改写", "basis": [], "agent": ""})
        owner_gate.propose_template(db, "u_km", "s2043x", {"target": "DSM 全景字段清单", "trigger": "知识管理员提议",
                                                          "kind": "全景字段清单 · 客户", "draft": "理由", "basis": [],
                                                          "agent": ""})
        db.commit()
    dsm = next(p for p in _get(("project_lead",), "/api/catalog/products") if p["code"] == "DSM")
    b = {x["kind"]: x["candidate"] for x in dsm["baselines"]}
    assert b == {"问卷": "改动 2 处 · 审核中", "资料清单": "改动 1 处 · 审核中", "观察清单": ""}
    soc = next(p for p in _get(("knowledge_admin",), "/api/catalog/products") if p["code"] == "SOC")
    assert all(x["candidate"] == "" for x in soc["baselines"])
    # 顾问看不到候选计数，只给空串
    dsm_c = next(p for p in _get(("consultant",), "/api/catalog/products") if p["code"] == "DSM")
    assert all(x["candidate"] == "" for x in dsm_c["baselines"])


# ---- 公司模板取值示例、产品模板包示例项目 ----

def test_template_variables_carry_virtual_example(mem) -> None:  # noqa: F811
    kinds = _get(("knowledge_admin",), "/api/settings/templates/kinds")["kinds"]
    notice = next(k for k in kinds if k["kind"] == "notice")
    ex = {v["name"]: v["example"] for v in notice["variables"]}
    assert ex["客户名"] == "BANK-A" and ex["数据保护等级"] == "标准保护"
    assert all(v["example"] for k in kinds for v in k["variables"])


def test_template_packs_carry_virtual_example_project() -> None:
    packs = _get(("knowledge_admin",), "/api/settings/template-packs")["packs"]
    by = {p["product"]: p["example_project"] for p in packs}
    assert by["SOC"] == "BANK-A" and by["IRE"] == "GRID-B"
    assert all(v.split("-")[0] in ("BANK", "GRID", "MFG") for v in by.values())


# ---- 接口 p95 ----

def test_api_p95_hourly_24_and_threshold() -> None:
    metrics.reset_api_latency()
    now = time.time()
    for ms in range(1, 101):                   # 1..100 毫秒，p95 = 95
        metrics.record_api_ms(ms, now)
    metrics.record_api_ms(3000, now - 3600)    # 上一小时一次慢请求
    metrics.record_api_ms(10, now - 25 * 3600)  # 窗外
    xs = metrics.api_p95(now)
    assert len(xs) == 24
    assert xs[-1]["ms"] == 95 and xs[-1]["count"] == 100
    assert xs[-2] == {"hour": xs[-2]["hour"], "ms": 3000, "count": 1}
    assert xs[-1]["hour"] == time.strftime("%H:00", time.gmtime(now + 8 * 3600))
    assert sum(x["count"] for x in xs) == 101
    metrics.reset_api_latency()
    d = _get(("sys_admin",), "/api/admin/status-trend")
    assert len(d["api_p95"]) == 24 and d["p95_alert_ms"] == 1000
    assert d["api_p95"][-1]["count"] >= 1      # 登录等 /api/ 请求已进本小时


def test_api_p95_tasks_second_series_2449() -> None:
    """#2449：运行状况 p95 图第二系列“我的任务 p95”，只算 /api/my-tasks 路由模板，只有毫秒数。"""
    metrics.reset_api_latency()
    now = time.time()
    metrics.record_api_ms(50, now, route="/api/my-tasks")
    metrics.record_api_ms(70, now, route="/api/my-tasks/{task_id}")
    metrics.record_api_ms(900, now, route="/api/projects")
    xs = metrics.api_p95_tasks(now)
    assert len(xs) == 24 and xs[-1]["ms"] == 70 and xs[-1]["count"] == 2
    assert metrics.api_p95(now)[-1]["count"] == 3          # 全部接口照算
    metrics.reset_api_latency()
    assert metrics.api_p95_tasks(now)[-1]["count"] == 0
    d = _get(("sys_admin",), "/api/admin/status-trend")
    assert len(d["api_p95_tasks"]) == 24
    assert set(d["api_p95_tasks"][0]) == {"hour", "ms", "count"}
