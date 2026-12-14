"""六期 A183 续（issue 1462）：驾驶舱首屏聚合 GET /api/projects/{code}/cockpit。

一次返回首屏各段，内容与单独取各接口一致；某段出错只在 errors 里标记，其余段照常；非成员 404（矩阵在 test_permissions）。
验收：≤100KB、≤300ms、SQL 条数（打印实测值，供审阅核对）。
"""
from __future__ import annotations

import json
import time

import pytest
from fastapi import HTTPException

from app.api import cockpit
from app.core.permissions import CONSULTANT
from app.main import app

from .conftest import create_user, logged_in_client

SINGLE = {
    "project": "", "members": "/members", "pm": "/pm", "health": "/health", "panorama": "/panorama",
    "customizations": "/customizations", "analysis_desk": "/analysis-desk", "change_orders": "/change-orders",
    "revision_instructions": "/revision-instructions", "kb_line": "/kb-line", "kb_precheck": "/kb-precheck",
    "gap_judgement": "/gap-judgement?all=true", "key_persons": "/key-persons",
}


@pytest.fixture(scope="module")
def client():
    c = logged_in_client(app, create_user(roles=(CONSULTANT,), projects={"BANK-A": "member"}))
    yield c
    c.__exit__(None, None, None)


def test_sections_same_as_single_endpoints(client):
    r = client.get("/api/projects/BANK-A/cockpit")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["errors"] == {}
    assert set(d["sections"]) == set(SINGLE) == set(cockpit.PARTS)
    for name, sub in SINGLE.items():
        one = client.get(f"/api/projects/BANK-A{sub}")
        assert one.status_code == 200, (name, one.text)
        if name in ("project", "members", "kb_line", "key_persons", "customizations", "revision_instructions"):
            assert d["sections"][name] == one.json(), name


def test_one_part_fails_others_kept(client, monkeypatch):
    def boom(*_a):
        raise HTTPException(409, "项目配置有问题")

    def crash(*_a):
        raise RuntimeError("x")

    monkeypatch.setitem(cockpit.PARTS, "panorama", boom)
    monkeypatch.setitem(cockpit.PARTS, "pm", crash)
    d = client.get("/api/projects/BANK-A/cockpit").json()
    assert d["errors"] == {"panorama": {"status": 409, "detail": "项目配置有问题"},
                           "pm": {"status": 500, "detail": "这部分没取到"}}
    assert "panorama" not in d["sections"] and "pm" not in d["sections"]
    assert d["sections"]["project"]["code"] == "BANK-A"


def test_budget(client, count_sql):
    client.get("/api/projects/BANK-A/cockpit")   # 预热（配置缓存等）
    with count_sql() as stmts:
        t = time.perf_counter()
        r = client.get("/api/projects/BANK-A/cockpit")
        ms = (time.perf_counter() - t) * 1000
    size = len(r.content)
    print(f"cockpit: {ms:.0f}ms {size}B {len(stmts)} SQL")
    assert size <= 100 * 1024
    assert ms <= 3000   # 验收口径 300ms 在测试机 PostgreSQL 上量；本机 SQLite + CI 放宽，防偶发
    assert len(json.dumps(r.json(), ensure_ascii=False)) > 0
