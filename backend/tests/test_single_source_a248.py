"""六期 A248（#1605，总成 v3.5 2.12 / 2.11 断言 4～5）：唯一数据源与条件实算。

- 全局时点：平台以服务器北京时间为“今天”（app/core/clock.py），节点状态带时点与逾期；
- 关口状态由条件实时算：已放行后条件被推翻（范围变更纳入后确认单未补签）不再显示“已放行”，放行快照保留；
- 范围变更纳入：沿依赖把下游已定稿交付件拉回“需更新”；已签的范围与计划确认单派“补签”待办给项目经理，
  补签回后关口恢复、待办消失。澄清、拒绝的不影响。只用虚拟客户。
"""
from __future__ import annotations

import io
import json
from datetime import date, datetime, timezone

import docx
import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, DeliverableSection, Project
from app.project import kb_precheck

from .conftest import create_user, logged_in_client
from .test_client_docs import _proof
from .test_gate0 import _pre
from .test_gates import _auth
from .test_runs import _new_project


@pytest.fixture()
def team(monkeypatch):
    monkeypatch.setattr(kb_precheck, "view", _pre(None))
    code = _new_project()
    pm = create_user(("consultant",), {code: "manager"})
    member = create_user(("consultant",), {code: "member"})
    with logged_in_client(app, pm) as c, logged_in_client(app, member) as m:
        yield code, c, m


def _page(text: str) -> bytes:
    d = docx.Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _sign(code: str, *codes: str, written: tuple[str, ...] = ()) -> None:
    """把交付件置为已签署（定稿），每份写一章正文；written 只写正文不签。"""
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        for d in p.deliverables:
            if d.code in codes or d.code in written:
                d.sections.append(DeliverableSection(seq=1, title="第一章", current_version=1, created_by="t"))
                if d.code in codes:
                    d.status = "signed"
        db.commit()


def _stale(code: str) -> dict[str, str]:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return {d.code: s.stale_reason for d in p.deliverables for s in d.sections if s.stale_reason}


def _change(c, code: str, decision: str = "adjust", affects: list[str] | None = None) -> int:
    r = c.post(f"/api/projects/{code}/change-orders",
               json={"request": f"客户新增分行范围 {decision} {affects}", "kind": "scope", "origin": "驾驶舱",
                     "affects": affects or []})
    assert r.status_code == 200, r.text
    oid = r.json()["id"]
    r = c.post(f"/api/projects/{code}/change-orders/{oid}/decide", json={"decision": decision})
    assert r.status_code == 200, r.text
    return oid


def _gate1(c, code: str) -> dict:
    return next(g for g in c.get(f"/api/projects/{code}/gates").json()["gates"] if g["id"] == "1")


def _resign(c, code: str) -> list[dict]:
    r = c.get("/api/my-tasks")
    assert r.status_code == 200, r.text
    return [t for t in r.json()["tasks"] if t["kind"] == "resign" and t["project_code"] == code]


def test_clock_today_is_beijing_date():
    assert clock.today(datetime(2026, 12, 31, 16, 0, tzinfo=timezone.utc)) == date(2027, 1, 1)
    assert clock.today(datetime(2026, 12, 31, 15, 59, tzinfo=timezone.utc)) == date(2026, 12, 31)
    assert clock.today(datetime(2026, 12, 31, 16, 0)) == date(2027, 1, 1)          # 无时区按 UTC
    assert clock.today() == clock.now().date() and clock.now().utcoffset().total_seconds() == 8 * 3600


def test_node_states_carry_platform_today_and_overdue(team):
    code, c, _ = team
    body = c.get(f"/api/projects/{code}/node-states").json()
    assert body["today"] == clock.today().isoformat()
    for n in body["nodes"]:
        assert n["overdue"] is bool(n["due"] and n["due"] < body["today"] and
                                    any(s["state"] != "done" for s in n["steps"]))


def _ripples(code: str) -> list[dict]:
    with SessionLocal() as db:
        return [json.loads(x.detail) for x in db.scalars(select(AuditLog).where(
            AuditLog.action == "change_order.ripple", AuditLog.project_code == code).order_by(AuditLog.id))]


def test_scope_change_pulls_downstream_signed_back_to_stale(team):
    code, c, _ = team
    _sign(code, "D1", "D2", "D4", written=("D3",))
    oid = _change(c, code)
    st = _stale(code)
    for d in ("D1", "D2"):                               # 无指定交付件：范围确认单 D1 及其下游 D2
        assert st[d].startswith(f"范围变更 BG-{oid:02d}")
    oid2 = _change(c, code, affects=["D3"])
    logs = _ripples(code)
    assert [x["deliverables"] for x in logs] == [["D1", "D2"], ["D4"]]   # D3 未定稿不拉回，其下游已签的 D4 拉回
    assert [x["change_order"] for x in logs] == [oid, oid2] and "客户新增" not in str(logs)    # 不记原文


def test_clarified_or_rejected_change_does_not_ripple(team):
    code, c, _ = team
    _sign(code, "D1", "D2")
    _change(c, code, decision="clarify")
    _change(c, code, decision="reject")
    assert _stale(code) == {}
    assert _resign(c, code) == []


def test_gate_reopens_after_scope_change_and_resign_closes_it(team):
    code, c, m = team
    _auth(code)
    assert _proof(c, code, _page("范围与计划确认单 甲方签字"), kind="scope").status_code == 201
    assert c.post(f"/api/projects/{code}/gates/1/release").status_code == 200
    assert _gate1(c, code)["status"] == "passed"
    assert _resign(c, code) == []

    oid = _change(c, code)
    g = _gate1(c, code)
    assert g["status"] == "stale" and g["status_name"] != "已放行"      # 条件被推翻不显示已放行
    assert g["released"]["by"]                                          # 放行快照保留
    chk = next(x for x in g["checks"] if x["key"] == "scope_signed")
    assert chk["met"] is False and f"BG-{oid:02d}" in chk["detail"] and chk["to"] == "n1-mat"

    cards = _resign(c, code)
    assert len(cards) == 1 and cards[0]["link"] == f"/project/{code}/n1-mat" and "补签" in cards[0]["title"]
    assert _resign(m, code) == []                                       # 只给项目经理
    ns = c.get(f"/api/projects/{code}/node-states").json()
    step = next(s for n in ns["nodes"] for s in n["steps"] if s["seg"] == "n1-mat")
    assert any("补签" in x["what"] for x in step["stale"])
    assert step["mine"] >= 1                                            # 节点角标 = 我的任务里该节点条数

    assert _proof(c, code, _page("范围与计划确认单 修订版 甲方签字"), kind="scope").status_code == 201
    assert _gate1(c, code)["status"] == "passed"
    assert _resign(c, code) == []
