"""六期 issue 1498：GET /api/projects/{code}/node-states——工序页顶部“该谁动手”5 态状态行与左栏状态灯的单一来源。

五态各一条（等前置 / Agent 起草中 / 待人处理 / 待客户 / 已定稿），需更新读时判（已标的章 + 上游在本稿之后改过），
待我处理数与 /api/my-tasks 同口径（本项目、本人可处理的卡），非项目成员 404。只用虚拟客户。
"""
from __future__ import annotations

import secrets
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.core.permissions import CONSULTANT
from app.main import app
from app.models import Deliverable, DeliverableSection, Project, User
from app.project import configs, node_states

from .conftest import create_user, logged_in_client


@pytest.fixture()
def proj():
    pm = create_user(roles=(CONSULTANT,))
    code = f"BANK-N{secrets.token_hex(2).upper()}"
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == pm[0]))
        configs.create(db, actor=pm[0], code=code, tier="standard", manager=user, product="SOC")
    c = logged_in_client(app, pm)
    yield c, code
    c.close()


def _get(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}/node-states")
    assert r.status_code == 200, r.text
    return r.json()


def _steps(body: dict) -> dict[str, dict]:
    return {s["seg"]: s for n in body["nodes"] for s in n["steps"]}


def _deliv(code: str, dcode: str, **kw) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == dcode))
        for k, v in kw.items():
            setattr(d, k, v)
        db.commit()


def _section(code: str, dcode: str, **kw) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == dcode))
        s = d.sections[0] if d.sections else None
        if s is None:
            s = DeliverableSection(deliverable_id=d.id, seq=1, title="第一章", created_by="t")
            db.add(s)
        for k, v in kw.items():
            setattr(s, k, v)
        db.commit()


def test_fresh_project_blocked_drafting_review_done(proj):
    c, code = proj
    body = _get(c, code)
    assert body["depth"] == "standard"
    st = _steps(body)
    assert list(st)[:1] == ["p0-facts"]                        # issue 2013：立项只剩项目全景
    assert st["p0-facts"]["state"] == "done"                     # 立项已过
    assert st["n1-mat"]["state"] == "drafting"                  # 当前阶段、交付件未开始 → Agent 起草
    assert st["n1-meet"]["state"] == "review"                   # 当前阶段的会 → 轮到人
    assert st["n1-meet"]["owner"] == "项目经理"
    b = st["n2-prep"]
    assert b["state"] == "blocked"                              # 阶段未到 → 等前置，还缺什么指向上一节点未完成的子项
    assert {m["to"] for m in b["missing"]} == {"n1-mat", "n1-meet"}
    assert all(m["label"].startswith("启动会 · ") for m in b["missing"])
    assert set(node_states.STATES) >= {s["state"] for s in st.values()}


def test_review_counts_match_my_tasks(proj):
    c, code = proj
    _deliv(code, "D1", status="review")
    body = _get(c, code)
    st = _steps(body)
    assert st["n1-mat"]["state"] == "review"
    assert st["n1-mat"]["mine"] >= 1                            # 待签署卡（docs?d=D1）落到启动会 · 材料
    tasks = c.get("/api/my-tasks?brief=true").json()["tasks"]
    mine = [t for t in tasks if not t["blocked"] and t["project_code"] == code]
    assert body["mine_total"] == len(mine)                      # 与我的任务同口径
    per = {}
    for t in mine:
        if s := node_states.seg_of_link(t["link"], code):
            per[s] = per.get(s, 0) + 1
    assert {s: v["mine"] for s, v in st.items() if v["mine"]} == {s: n for s, n in per.items() if s in st}
    n1 = next(n for n in body["nodes"] if n["id"] == "n1")
    assert n1["mine"] == sum(s["mine"] for s in n1["steps"])


def test_signed_waits_client_then_done(proj):
    c, code = proj
    _deliv(code, "D3", status="signed")                         # issue 2024：事实清单与报告同在中期材料一页
    _deliv(code, "D4", status="signed")                         # 签署后要客户确认的件，未收到确认 → 待客户
    st = _steps(_get(c, code))
    assert st["n3-report"]["state"] == "client" and st["n3-report"]["client"] >= 1
    _deliv(code, "D1", status="signed")                         # 不需要客户确认的件签完 → 已定稿
    assert _steps(_get(c, code))["n1-mat"]["state"] == "done"


def test_stale_read_time(proj):
    c, code = proj
    _deliv(code, "D2", status="drafting")
    old = utcnow() - timedelta(days=2)
    _section(code, "D2", current_version=1, updated_at=old, stale_reason="")
    _deliv(code, "D1", updated_at=old - timedelta(days=1))
    assert _steps(_get(c, code))["n2-prep"]["stale"] == []
    _deliv(code, "D1", updated_at=utcnow())                     # 上游在本稿之后改过 → 读时判需更新，不落库
    s = _steps(_get(c, code))["n2-prep"]["stale"]
    assert len(s) == 1 and s[0]["to"].startswith("n1-mat")
    _section(code, "D2", stale_reason="启动会回流：范围改了")      # 已标需更新的章也算
    assert len(_steps(_get(c, code))["n2-prep"]["stale"]) == 2


def test_non_member_404(proj):
    _, code = proj
    other = logged_in_client(app, create_user(roles=(CONSULTANT,)))
    try:
        assert other.get(f"/api/projects/{code}/node-states").status_code == 404
    finally:
        other.close()


def test_seg_of_link():
    f = node_states.seg_of_link
    assert f("/project/BANK-A/docs?d=D4", "BANK-A") == "n3-report"
    assert f("/project/BANK-A/deliverables/D5", "BANK-A") == "n4-plan"
    assert f("/project/BANK-A/n2-run?tab=daily&day=3", "BANK-A") == "n2-run"
    assert f("/project/GRID-B/n2-run", "BANK-A") == ""
    assert f("/kb/card/source?ref=1", "BANK-A") == ""


def test_a237_survey_segment_two_items():
    """A237（总成 5.13）：调研段只留 调研准备、现场调研，与前端 navTree 一致；旧回收、验证地址的卡算到现场调研。"""
    for d in ("standard", "deep"):
        n2 = next(n for n in node_states.NODES[d] if n[0] == "n2")
        assert n2[1:] == ("现场访谈", [("n2-prep", "调研准备"), ("n2-run", "现场调研")])
    f = node_states.seg_of_link
    assert f("/project/BANK-A/n2-back?tab=docs", "BANK-A") == "n2-run"
    assert f("/project/BANK-A/n2-verify", "BANK-A") == "n2-run"


def test_a237_client_survey_chase_counts_on_run(monkeypatch):
    """A237：资料清单类催收件（无交付件、非会后回流、非授权台账）算到现场调研，不再算到已撤的回收。"""
    monkeypatch.setattr(node_states.meeting_returns, "pending", lambda db, p: [])
    monkeypatch.setattr(node_states.pm_line, "chase", lambda db, p: {"items": [
        {"source": "资料清单", "what": "网络架构说明"},
        {"source": "关口 1", "what": "授权"},
    ]})
    assert node_states._client(None, None) == {"n2-run": 1, "n1-meet": 1}  # type: ignore[arg-type]


def test_2024_mid_plan_packs_one_page():
    """issue 2024（60-v10 NAV）：中期段只留 中期材料 + 中期会，方案段只留 方案材料 + 方案会，与前端 navTree 一致；
    事实清单归中期材料（事实清单页签），旧子项地址的卡算到并入的那一页。"""
    for d in ("standard", "deep"):
        n3 = next(n for n in node_states.NODES[d] if n[0] == "n3")
        n4 = next(n for n in node_states.NODES[d] if n[0] == "n4")
        assert n3[2] == [("n3-report", "材料"), ("n3-meet", "会议")]
        assert n4[2] == [("n4-plan", "材料"), ("n4-meet", "会议")]
    assert node_states.deliv_seg("D3") == node_states.deliv_seg("D4") == "n3-report"
    assert node_states.deliv_to("D3") == "n3-report?part=facts&d=D3"
    assert node_states.deliv_to("D4") == "n3-report?tab=wb"
    assert node_states.deliv_to("D6") == "n4-plan?d=D6"
    f = node_states.seg_of_link
    assert f("/project/BANK-A/n3-facts?d=D3", "BANK-A") == "n3-report"
    assert f("/project/BANK-A/n3-slides", "BANK-A") == "n3-report"
    assert f("/project/BANK-A/n4-slides?tab=qa", "BANK-A") == "n4-plan"
