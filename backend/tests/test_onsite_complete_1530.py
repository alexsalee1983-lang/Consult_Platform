"""六期 E7（issue 1530）：现场段补齐——技术验证记录表（只深度交付）、今日场次（驾驶舱与我的任务进调研助手）。

验收：技术验证仅深度交付可见；记录含口令 / IP 被 guard 拦截，可只记“已查看，未记录”；原始记录收尾后只读、只能追加更正；
今日场次链接落对场次与模式。虚拟客户数据，项目用 test_deliverables._new_project 现建。
"""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog
from app.project import research

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def deep():
    code = _new_project()
    lu = create_user(("consultant",), {code: "member"})
    lead = logged_in_client(app, lu)
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    r = pm.post(f"/api/projects/{code}/depth", json={"depth": "deep", "reason": "客户要求整改验证"})
    assert r.status_code == 200, r.text
    yield code, lead, pm, lu[0]
    for c in (lead, pm):
        c.__exit__(None, None, None)


def _b(code: str) -> str:
    return f"/api/projects/{code}/research"


def _sess(c, code: str, kind: str, day: date | None = None, start: bool = True) -> dict:
    r = c.post(f"{_b(code)}/sessions", json={"kind": kind, "dept": "信息科技部",
                                             "day": (day or research.bj_today()).isoformat()})
    assert r.status_code == 201, r.text
    s = r.json()
    if start:
        assert c.post(f"{_b(code)}/sessions/{s['id']}/start").status_code == 200
    return s


def _rec(c, code: str, mid: int, expect: int = 201, **kw) -> dict:
    body = {"checkpoint": "CP-T1", "item": "核查边界访问控制策略", "method": "配置核查", "record": "策略已按最小化配置",
            "status": "meets", **kw}
    r = c.post(f"{_b(code)}/tech/{mid}", json=body)
    assert r.status_code == expect, r.text
    return r.json()


def test_tech_record_table_deep_only(deep):
    code, lead, *_ = deep
    t = _sess(lead, code, "tech")
    _rec(lead, code, t["id"])
    _rec(lead, code, t["id"], checkpoint="CP-T2", item="查看口令策略", record="", unrecorded=True, status="部分")
    r = lead.get(f"{_b(code)}/tech/{t['id']}")
    assert r.status_code == 200, r.text
    rows = r.json()["rows"]
    assert [x["checkpoint"] for x in rows] == ["CP-T1", "CP-T2"]
    assert rows[0]["item"] == "核查边界访问控制策略" and rows[0]["method"] == "配置核查"
    assert rows[0]["status_name"] == "符合" and rows[1]["status_name"] == "部分"
    assert rows[1]["record"] == "已查看，未记录"
    # 技术验证结果进取证矩阵“技术验证”列
    mx = lead.get(f"{_b(code)}/matrix").json()
    assert any(c["key"] == "tech" for c in mx["columns"])
    # 不是技术验证场次的不出记录表
    iv = _sess(lead, code, "interview")
    assert lead.get(f"{_b(code)}/tech/{iv['id']}").status_code == 404
    _rec(lead, code, iv["id"], expect=422)


def test_tech_record_standard_project_hidden():
    code = _new_project()
    with logged_in_client(app, create_user(("consultant",), {code: "member"})) as c:
        assert c.post(f"{_b(code)}/sessions", json={"kind": "tech", "dept": "信息科技部"}).status_code == 422
        assert c.get(f"{_b(code)}/sessions").json()["kinds"].get("tech") is None


def test_tech_record_guard(deep):
    code, lead, *_ = deep
    t = _sess(lead, code, "tech")
    _rec(lead, code, t["id"], expect=422, record="管理口令是 P@ssw0rd123，服务器 10.1.2.3")
    _rec(lead, code, t["id"], expect=422, item="核查 10.1.2.3 的口令 P@ssw0rd123")
    with SessionLocal() as db:
        logs = list(db.scalars(select(AuditLog).where(AuditLog.project_code == code)))
    assert all("P@ssw0rd123" not in str(x.detail) for x in logs)


def test_tech_record_readonly_after_wrap_correct_appends(deep):
    code, lead, *_ = deep
    t = _sess(lead, code, "tech")
    row = _rec(lead, code, t["id"], status="fails", record="未见日志留存配置")
    assert lead.post(f"{_b(code)}/sessions/{t['id']}/end").status_code == 200
    r = lead.post(f"{_b(code)}/sessions/{t['id']}/wrap", json={})
    assert r.status_code == 200, r.text
    _rec(lead, code, t["id"], expect=409)                                     # 原始记录只读
    url = f"{_b(code)}/tech/{t['id']}/{row['id']}/correct"
    assert lead.post(url, json={"record": "口令 P@ssw0rd123", "status": "meets", "reason": "复核"}).status_code == 422
    r = lead.post(url, json={"record": "复核后见日志留存 180 天", "status": "meets", "reason": "客户补看配置"})
    assert r.status_code == 201, r.text
    rows = lead.get(f"{_b(code)}/tech/{t['id']}").json()["rows"]
    assert rows[0]["record"] == "未见日志留存配置" and rows[0]["raw_status"] == "fails"   # 原始记录不动
    assert rows[0]["status"] == "meets" and len(rows[0]["corrections"]) == 1
    assert rows[0]["corrections"][0]["record"] == "复核后见日志留存 180 天"
    assert "sign" not in rows[0]                                             # 不走评审签字


def test_today_sessions_link(deep):
    code, lead, *_ = deep
    iv = _sess(lead, code, "interview", start=False)
    ob = _sess(lead, code, "observe", start=False)
    _sess(lead, code, "interview", day=research.bj_today() + timedelta(days=1), start=False)   # 明天的不出
    r = lead.get("/api/research/today")
    assert r.status_code == 200, r.text
    items = [x for x in r.json()["items"] if x["project"] == code]
    assert {x["id"] for x in items} == {iv["id"], ob["id"]}
    got = {x["id"]: x for x in items}
    assert got[iv["id"]]["mode"] == "interview" and got[iv["id"]]["mode_name"] == "访谈"
    assert got[ob["id"]]["mode_name"] == "观察"
    assert got[iv["id"]]["href"] == f"/project/{code}/n2-run?tab=sess&session={iv['id']}&mode=interview"
    # 非项目成员看不到别的项目的场次
    with logged_in_client(app, create_user(("consultant",), {})) as other:
        assert all(x["project"] != code for x in other.get("/api/research/today").json()["items"])


# ---- 第 4 条：合同要求交周报的，在 交付设置 › 定制 里开“调研周报”交付件（默认关），本周进展取每日进度摘要汇总 ----

def test_research_weekly_default_off_pm_opens(deep):
    code, lead, pm, _ = deep
    r = lead.get(f"{_b(code)}/weekly")
    assert r.status_code == 200 and r.json()["on"] is False
    items = lead.get(f"/api/projects/{code}/customizations").json()["items"]
    assert not [i for i in items if i["action"] == "open"]
    # 只有项目经理能开
    assert lead.post(f"/api/projects/{code}/customizations/research-weekly").status_code == 403
    r = pm.post(f"/api/projects/{code}/customizations/research-weekly")
    assert r.status_code == 201, r.text
    it = r.json()
    assert it["status"] == "active" and it["action"] == "open" and it["section_title"] == "调研周报"
    assert it["source_name"] == "合同要求" and it["layer"] == "客户书面要求"
    assert pm.post(f"/api/projects/{code}/customizations/research-weekly").status_code == 409
    assert lead.get(f"{_b(code)}/weekly").json()["on"] is True
    with SessionLocal() as db:
        from app.models import Project
        from app.project import customizations as cz
        p = db.scalar(select(Project).where(Project.code == code))
        assert cz.prompt_block(db, p, "D2") == ""          # 开交付件不进起草提示词、不触发上游变更
        acts = [a.action for a in db.scalars(select(AuditLog).where(AuditLog.project_code == code))]
    assert "customization.open_weekly" in acts
    # 恢复默认（撤回）即关
    assert pm.post(f"/api/projects/{code}/customizations/{it['id']}/withdraw").status_code == 200
    assert lead.get(f"{_b(code)}/weekly").json()["on"] is False


def test_research_weekly_sums_daily(deep):
    code, lead, pm, _ = deep
    assert pm.post(f"/api/projects/{code}/customizations/research-weekly").status_code == 201
    today = research.bj_today()
    _sess(lead, code, "interview", today)
    _sess(lead, code, "observe", today)
    w = lead.get(f"{_b(code)}/weekly", params={"day": today.isoformat()}).json()
    monday = today - timedelta(days=today.weekday())
    assert w["week_start"] == monday.isoformat() and w["week_end"] == (monday + timedelta(days=6)).isoformat()
    daily = [lead.get(f"{_b(code)}/daily", params={"day": d}).json() for d in (x["day"] for x in w["days"])]
    assert w["sessions"] == sum(d["sessions"] for d in daily) >= 2
    assert w["new_asks"] == sum(d["new_asks"] for d in daily)
    assert w["new_receivables"] == sum(d["new_receivables"] for d in daily)
    assert "本周进展" in w["text"] and f"场次 {w['sessions']} 场" in w["text"]


def test_research_weekly_non_member_404(deep):
    code, *_ = deep
    with logged_in_client(app, create_user(("consultant",), {})) as c:
        assert c.get(f"{_b(code)}/weekly").status_code == 404
        assert c.post(f"/api/projects/{code}/customizations/research-weekly").status_code == 404
