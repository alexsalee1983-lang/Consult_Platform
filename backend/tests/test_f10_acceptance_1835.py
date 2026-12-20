"""#1835（总成附录 F.10 续第三批）：知识全景、健康总览、保鲜与变化监测验收用例里后端可判的条件。
只用虚拟数据；其余用例对照见 PR 描述。"""
import uuid

from fastapi.testclient import TestClient

from app.core.db import SessionLocal
from app.kb import reconcile as rc
from app.main import app

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project

TAG = uuid.uuid4().hex[:6].upper()
KB_READS = ("/api/kb/panorama", "/api/kb/panorama/domains/MON", "/api/kb/health/overview",
            "/api/kb/health/cell?product=SOC&domain=MON")


def test_ac_kpano_05_and_health_05_no_business_role_403() -> None:
    """AC-kpano-05、AC-health-05：系统管理员、安全审计员、无角色读知识全景、健康总览一律 403；未登录 401；
    顾问可读（只读）。"""
    for roles in (("sys_admin",), ("security_auditor",), ()):
        with logged_in_client(app, create_user(roles)) as c:
            for url in KB_READS:
                assert c.get(url).status_code == 403, (roles, url)
    with logged_in_client(app, create_user(("consultant",))) as c:
        assert c.get("/api/kb/panorama").status_code == 200
        assert c.get("/api/kb/health/overview").status_code == 200
        assert c.get("/api/kb/gaps/board").status_code == 403         # 缺口去向只给能处理的人
    assert TestClient(app).get("/api/kb/panorama").status_code == 401


def test_ac_kpano_05_unseen_item_404() -> None:
    """AC-kpano-05：条目详情取不存在或无权看的条目 → 404，不出标题。"""
    with logged_in_client(app, create_user(("consultant",))) as c:
        r = c.get("/api/kb/items/KB-999999")
        assert r.status_code == 404


def test_ac_health_11_heat_cell_and_drawer_same_source() -> None:
    """AC-health-11（6.0 第 4 条）：同一格在热力图与格子抽屉里状态一致——热力图格按章节最差一档着色，
    抽屉 state 取同一份对账；状态只用四态、原因只用四类。"""
    order = ("writable", "weak", "blocked", "undefined")
    with SessionLocal() as db:
        ov = rc.overview(db, product="SOC", industry="银行", region="CN")
        row = ov["cells"][0]
        for dom, counts in row["domains"].items():
            heat = "undefined" if "undefined" in counts else max(
                (k for k in order[:3] if counts.get(k)), key=order.index, default="undefined")
            c = rc.cell(db, "SOC", dom, industry="银行", region="CN")
            assert c is not None and c["state"] in order
            assert c["state"] == heat, (dom, counts, c["state"])
            assert set(c["reasons"]) <= {"missing", "stale", "untrusted", "unfound", "upcoming"}
            for s in c["slots"]:
                assert s["reason"] in {"missing", "stale", "untrusted", "unfound", "upcoming"}
    assert set(rc.REASONS.values()) == {"没有", "过时", "不可信", "找不到"}


def test_ac_fresh_12_non_member_404() -> None:
    """AC-fresh-12：非项目成员取交付件（含“依据已换版”更新）与勘误页 → 404，不出项目名。"""
    code = _new_project()
    with logged_in_client(app, create_user(("consultant",))) as c:
        for url in (_base(code), f"{_base(code)}/errata"):
            r = c.get(url)
            assert r.status_code == 404 and code not in r.text, url
