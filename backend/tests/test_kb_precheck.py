"""六期 A101：知识预检（建项后按产品 × 行业 × 地域取 B70 章节可写状态）与“生成补齐”推进缺口池（导入计划）。
只用虚拟客户与打桩的对账结果；缺口池（KbGap）走真实知识区表。"""
import json
import secrets
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import gap_plan
from app.main import app
from app.models import AuditLog, KbGap, Project
from app.project import kb_writable

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


def _result(tag: str) -> dict:
    """D4 第 1 章不能写（依据条款缺 + 实践槽位缺）、第 2 章勉强（方法槽位勉强）、第 3 章可写、第 9 章需求未定义。"""
    basis = {"slot": f"{tag}-basis", "layer": "依据", "state": "missing", "reasons": ["none"], "checkpoint": "X.1",
             "clauses": [{"fw": f"FW-{tag}", "clause": "8.1", "state": "missing"},
                         {"fw": f"FW-{tag}", "clause": "8.2", "state": "ok"}]}
    pit = {"slot": f"{tag}-pit", "layer": "实践", "state": "missing", "reasons": ["none"], "checkpoint": "X.2"}
    mtd = {"slot": f"{tag}-mtd", "layer": "方法", "state": "weak", "reasons": ["untrusted"], "checkpoint": "X.3"}
    ok = {"slot": f"{tag}-ok", "layer": "方法", "state": "ok", "reasons": [], "checkpoint": "X.4"}

    def ch(key: str, status: str, slots: list[dict]) -> dict:
        return {"chapter": f"SOC.{key}", "title": "", "status": status, "slots": slots}
    return {"industry": "银行", "jurisdiction": "CN", "rate": 33, "chapter_list": [
        ch("D4.ch1", "blocked", [basis, pit, ok]), ch("D4.ch2", "weak", [mtd]), ch("D4.ch3", "writable", [ok]),
        ch("D4.ch9", "grey", [])]}


@pytest.fixture
def stub(monkeypatch):
    tag = "a101" + secrets.token_hex(4)
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", _result(tag)))
    return tag


def _project(weeks: int = 10) -> str:
    code = _new_project()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.total_weeks = weeks
        db.commit()
    return code


def test_precheck_view_states_need_by_and_source(stub):
    code = _project(weeks=10)
    with logged_in_client(app, create_user(("consultant",), {code: "member"})) as c:
        r = c.get(f"/api/projects/{code}/kb-precheck")
        assert r.status_code == 200
        j = r.json()
    assert (j["product"], j["industry"], j["jurisdiction"], j["defined"]) == ("SOC", "银行", "CN", True)
    assert [(x["chapter"], x["status"]) for x in j["chapters"]] == [
        ("SOC.D4.ch1", "blocked"), ("SOC.D4.ch2", "weak"), ("SOC.D4.ch3", "writable")]      # 灰不出
    assert j["counts"] == {"writable": 1, "weak": 1, "blocked": 1}
    assert j["need_by"] == (date.today() + timedelta(weeks=10)).isoformat()
    assert j["need_by_source"] == "start_plus_weeks" and "A100" in j["need_by_note"]
    keys = {g["key"]: g for g in j["gaps"]}
    assert set(keys) == {f"FW-{stub}", f"slot:SOC:{stub}-pit", f"slot:SOC:{stub}-mtd"}   # 可用槽位、可用条款不出
    assert all(g["state"] == "pending" and not g["pushed"] for g in j["gaps"])           # 还没推入
    assert all(g["id"] is None for g in j["gaps"])                                         # 总成 6.8 A1：未推入无缺口编号
    assert j["pushed"] == 0 and j["intake_link"].startswith("/kb/intake")


def test_fill_pushes_gaps_into_pool_with_project_deadline(stub):
    code = _project(weeks=6)
    want = date.today() + timedelta(weeks=6)
    with SessionLocal() as db:                             # 缺口池里已有同键缺口、需要日期更晚：取更早的
        db.add(KbGap(gap_key=f"slot:SOC:{stub}-pit", kinds={"business": 1}, events=["rec-x"],
                     need_by=want + timedelta(days=30)))
        db.commit()
    pm, member = create_user(("consultant",), {code: "manager"}), create_user(("consultant",), {code: "member"})
    with logged_in_client(app, pm) as c, logged_in_client(app, member) as m:
        assert m.post(f"/api/projects/{code}/kb-precheck/fill").status_code == 403       # 只有项目经理
        r = c.post(f"/api/projects/{code}/kb-precheck/fill")
        assert r.status_code == 200
        j = r.json()
        assert j["pushed"] == 3 and all(g["pushed"] and g["state"] == "open" for g in j["gaps"])
        assert all(isinstance(g["id"], int) for g in j["gaps"])                            # “去补齐”按编号预填投料箱 / 定位缺口
        again = c.post(f"/api/projects/{code}/kb-precheck/fill").json()                  # 重复点不重复记信号
        assert again["pushed"] == 3
        view = c.get(f"/api/projects/{code}/kb-precheck").json()
        assert view["pushed"] == 3
    with SessionLocal() as db:
        rows = {g.gap_key: g for g in db.scalars(select(KbGap).where(KbGap.gap_key.in_(
            [f"FW-{stub}", f"slot:SOC:{stub}-pit", f"slot:SOC:{stub}-mtd"])))}
        assert len(rows) == 3
        assert all(g.status == "open" and g.need_by == want and g.due == want for g in rows.values())
        assert rows[f"FW-{stub}"].need == "法规" and rows[f"slot:SOC:{stub}-pit"].need == "实践"
        assert all(len([e for e in g.events if e.startswith("pre-")]) == 1 for g in rows.values())
        assert all(code not in e for g in rows.values() for e in g.events)                # 知识侧看不到项目代号
        logs = list(db.scalars(select(AuditLog).where(
            AuditLog.action == "project.kb_precheck.fill", AuditLog.project_code == code,
            AuditLog.result == "allowed").order_by(AuditLog.id)))
        assert logs and json.loads(logs[-1].detail)["gaps"] == 3 and "FW-" not in logs[-1].detail


def test_route_keeps_project_deadline(stub):
    """B45 每周分流重算需要日期时不冲掉项目倒排的期限（取更早）。"""
    code = _project(weeks=4)
    with logged_in_client(app, create_user(("consultant",), {code: "manager"})) as c:
        assert c.post(f"/api/projects/{code}/kb-precheck/fill").status_code == 200
    with SessionLocal() as db:
        gap_plan.route(db, date.today(), paths=[])
    with SessionLocal() as db:
        g = db.scalar(select(KbGap).where(KbGap.gap_key == f"slot:SOC:{stub}-pit"))
        assert g.need_by == date.today() + timedelta(weeks=4)


def test_undefined_product_and_non_member(monkeypatch):
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", None))
    code = _project()
    with logged_in_client(app, create_user(("consultant",), {code: "manager"})) as c, \
            logged_in_client(app, create_user(("consultant",))) as other:
        j = c.get(f"/api/projects/{code}/kb-precheck").json()
        assert j["defined"] is False and j["chapters"] == [] and j["gaps"] == []
        assert c.post(f"/api/projects/{code}/kb-precheck/fill").json()["pushed"] == 0
        assert other.get(f"/api/projects/{code}/kb-precheck").status_code == 404
        assert other.post(f"/api/projects/{code}/kb-precheck/fill").status_code == 404


def test_snapshot_on_project_day():
    """K3（#1228，口径 K048）：预检卡记下立项当日的知识快照号——取立项日及以前最近一份每日快照，事后按立项日可查。"""
    from app.models.kb import KbHealthSnapshot
    from app.project import kb_precheck

    day = date(2001, 1, 5)
    with SessionLocal() as db:
        if db.scalar(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date == day)) is None:
            db.add(KbHealthSnapshot(snap_date=day, rules_version="r4"))
            db.commit()
        snap = db.scalar(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date == day))
        assert kb_precheck.snapshot_on(db, date(2001, 1, 7)) == {"id": snap.id, "date": "2001-01-05", "label": "S-20010105"}
        assert kb_precheck.snapshot_on(db, date(1990, 1, 1)) is None


def test_precheck_view_carries_snapshot(stub):
    code = _project()
    with logged_in_client(app, create_user(("consultant",), {code: "member"})) as c:
        j = c.get(f"/api/projects/{code}/kb-precheck").json()
    assert "snapshot" in j and (j["snapshot"] is None or j["snapshot"]["label"].startswith("S-"))
