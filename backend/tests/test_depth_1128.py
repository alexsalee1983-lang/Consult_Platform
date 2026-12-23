"""六期 #1128：立项选咨询档位（标准 / 深度）、改档走变更留审计；知识取舍卡 to 业务负责人、cc 项目经理。
只用虚拟客户；对账结果打桩（同 test_b48_preflight_gap）。"""
from __future__ import annotations

import json
import secrets
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT, PROJECT_LEAD
from app.main import app
from app.models import AuditLog, ContractCard, Project, ProjectConfig, User
from app.project import depth, kb_writable
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client
from .test_b48_preflight_gap import _result


def _create(lead_user, **extra) -> tuple[str, tuple]:
    code = f"DP-{secrets.token_hex(3).upper()}"
    mgr = create_user((CONSULTANT,))
    with logged_in_client(app, lead_user) as c:
        r = c.post("/api/projects", json={"code": code, "tier": "standard", "product": "SOC", "industry": "银行",
                                          "manager": mgr[0], **extra})
    assert r.status_code == 201, r.text
    return code, mgr


def _audits(code: str, action: str) -> list[tuple[str, dict]]:
    """[(result, detail)]；detail 是 JSON 文本。"""
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == action))
        return [(a.result, json.loads(a.detail or "{}")) for a in rows]


# ---------- ① 立项选档 ----------

def test_create_with_deep_depth_and_default_standard():
    lead = create_user((PROJECT_LEAD,))
    deep, mgr = _create(lead, depth="deep")
    std, _ = _create(lead)
    with logged_in_client(app, mgr) as c:
        p = c.get(f"/api/projects/{deep}").json()
        assert p["depth"] == "deep"
        v = c.get(f"/api/projects/{deep}/depth").json()
    assert v["name"] == "深度" and "证据充分 · 整改可落地" in v["note"]
    assert v["allowed_actions"] == ["change"]
    text = json.dumps(v, ensure_ascii=False)
    assert not any(w in text for w in ("经得起检查", "迎检", "测评结论", "认证结论"))   # 资质边界
    with logged_in_client(app, lead) as c:
        assert c.post("/api/projects", json={"code": f"DP-{secrets.token_hex(3).upper()}", "tier": "standard",
                                             "product": "SOC", "industry": "银行", "depth": "huge"}).status_code == 422
    with SessionLocal() as db:
        assert db.scalar(select(Project).where(Project.code == std)) is not None
        p = db.scalar(select(Project).where(Project.code == std))
        assert depth.get(db, p) == "standard"
    assert _audits(deep, "project.create")[0][1].get("depth") == "deep"


def test_change_depth_only_by_manager_with_reason_and_audit():
    lead = create_user((PROJECT_LEAD,))
    code, mgr = _create(lead)
    member = create_user((CONSULTANT,), {code: "member"})
    with logged_in_client(app, member) as c:
        r = c.post(f"/api/projects/{code}/depth", json={"depth": "deep", "reason": "客户要求整改验证"})
        assert r.status_code == 403
        assert c.get(f"/api/projects/{code}/depth").json()["allowed_actions"] == []
    outsider = create_user((CONSULTANT,))
    with logged_in_client(app, outsider) as c:
        assert c.post(f"/api/projects/{code}/depth", json={"depth": "deep", "reason": "x"}).status_code == 404
    with logged_in_client(app, mgr) as c:
        assert c.post(f"/api/projects/{code}/depth", json={"depth": "deep"}).status_code == 422      # 没写理由
        assert c.post(f"/api/projects/{code}/depth", json={"depth": "standard", "reason": "x"}).status_code == 409
        r = c.post(f"/api/projects/{code}/depth", json={"depth": "deep", "reason": "客户追加整改验证与月度例会"})
        assert r.status_code == 200 and r.json()["depth"] == "deep"
        assert c.get(f"/api/projects/{code}").json()["depth"] == "deep"
    ok = [d for r, d in _audits(code, "project.depth.change") if r == "allowed"]
    assert len(ok) == 1 and ok[0]["old"] == "standard" and ok[0]["new"] == "deep"
    assert "客户追加" not in json.dumps(ok[0], ensure_ascii=False)          # 审计不记理由原文
    assert [r for r, _ in _audits(code, "project.depth.change") if r == "denied"] == ["denied"]


def test_intake_has_no_quote_after_mandays_offline():
    """#2012（总成 9.2 人日全部下线）：立项总览不再带报价估算（人日 × 规模系数）。"""
    lead = create_user((PROJECT_LEAD,))
    code, mgr = _create(lead, depth="deep")
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(ContractCard(project_id=p.id, version=1, basis_kind="manual", status="draft", created_by="t",
                            fields={"amount": {"value": "60 万元"}}))
        db.commit()
    with logged_in_client(app, mgr) as c:
        r = c.get(f"/api/projects/{code}/intake")
    assert r.status_code == 200 and "quote" not in r.json() and "人日" not in r.text


# ---------- ② 知识取舍卡归属 ----------

@pytest.fixture
def blocked(monkeypatch):
    tag = "t1128" + secrets.token_hex(4)
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", _result(tag)))
    return tag


def _uid(name: str) -> User:
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == name))


def test_tradeoff_card_goes_to_lead_not_manager(blocked):
    lead = create_user((PROJECT_LEAD,))
    code, mgr = _create(lead)
    other_lead = create_user((PROJECT_LEAD,))       # 不是成员的业务负责人
    with logged_in_client(app, mgr) as c:
        j = c.get(f"/api/projects/{code}/kb-precheck").json()
        d = j["decision"]
        assert d["state"] == "pending" and (d["to"], d["cc"]) == ("业务负责人", "项目经理")
        assert d["allowed_actions"] == ["note"] and "不能代决" in d["blocked_reason"]
        # 项目经理不能代决（403），也不能借“生成补齐”以外的路子决定
        assert c.post(f"/api/projects/{code}/kb-precheck/decide", json={"choice": "go"}).status_code == 403
        r = c.post(f"/api/projects/{code}/kb-precheck/note", json={"text": "客户希望先开工，第 3 章可延后"})
        assert r.status_code == 200 and r.json()["notes"][0]["text"].startswith("客户希望")
        assert c.post(f"/api/projects/{code}/kb-precheck/note", json={"text": "口令 password=Abcd!2345xyz"}).status_code == 422
    member = create_user((CONSULTANT,), {code: "member"})
    with logged_in_client(app, member) as c:
        d = c.get(f"/api/projects/{code}/kb-precheck").json()["decision"]
        assert d["allowed_actions"] == []
        assert c.post(f"/api/projects/{code}/kb-precheck/note", json={"text": "我也说一句"}).status_code == 403
    # 我的任务：业务负责人收到卡，项目经理没有
    with SessionLocal() as db:
        lt = [t for t in mt.collect(db, _uid(other_lead[0]), routed=True) if t.kind == "kb_tradeoff"]
        mine = [t for t in lt if t.project_code == code]
        assert len(mine) == 1 and mine[0].link == f"/my-tasks?focus=kb_tradeoff:{mine[0].ref_id}" and mt.GROUP_OF["kb_tradeoff"] == "approve" and mine[0].action == "去决定"
        assert "意见" in mine[0].situation
        assert not [t for t in mt.collect(db, _uid(mgr[0]), routed=True) if t.kind == "kb_tradeoff"]
    with logged_in_client(app, other_lead) as c:
        rows = [x for x in c.get("/api/kb-tradeoffs").json() if x["code"] == code]
        assert rows and rows[0]["allowed_actions"] == ["decide"] and rows[0]["notes"]
        r = c.post(f"/api/projects/{code}/kb-precheck/decide", json={"choice": "go"})
        assert r.status_code == 200 and r.json()["choice"] == "go" and r.json()["allowed_actions"] == []
        assert c.post(f"/api/projects/{code}/kb-precheck/decide", json={"choice": "wait"}).status_code == 409
        assert not [x for x in c.get("/api/kb-tradeoffs").json() if x["code"] == code]
    with logged_in_client(app, mgr) as c:
        d = c.get(f"/api/projects/{code}/kb-precheck").json()["decision"]
        assert d["state"] == "decided" and d["choice_name"] == "不等，按勉强写" and d["by"] == other_lead[0]
    notes = _audits(code, "project.kb_tradeoff.note")
    assert any(r == "allowed" for r, _ in notes)
    assert "客户希望" not in json.dumps(notes, ensure_ascii=False)
    assert [d["choice"] for r, d in _audits(code, "project.kb_tradeoff.decide") if r == "allowed"] == ["go"]


def test_wait_pushes_gaps_and_non_lead_gets_403_without_existence_leak(blocked):
    lead = create_user((PROJECT_LEAD,))
    code, mgr = _create(lead)
    with logged_in_client(app, mgr) as c:
        c.get(f"/api/projects/{code}/kb-precheck")
    consultant = create_user((CONSULTANT,))
    with logged_in_client(app, consultant) as c:
        assert c.post("/api/projects/NOPE-1/kb-precheck/decide", json={"choice": "go"}).status_code == 403
        assert c.get("/api/kb-tradeoffs").status_code == 403
    with logged_in_client(app, lead) as c:
        assert c.post("/api/projects/NOPE-1/kb-precheck/decide", json={"choice": "go"}).status_code == 404
        r = c.post(f"/api/projects/{code}/kb-precheck/decide", json={"choice": "wait"})
        assert r.status_code == 200 and r.json()["choice"] == "wait"
    assert _audits(code, "project.kb_precheck.fill")                     # 等补齐 = 生成补齐


def test_card_withdrawn_when_nothing_blocked(monkeypatch, blocked):
    lead = create_user((PROJECT_LEAD,))
    code, mgr = _create(lead)
    with logged_in_client(app, mgr) as c:
        assert c.get(f"/api/projects/{code}/kb-precheck").json()["decision"]["state"] == "pending"
        r = _result("t1128none")
        r["chapter_list"] = r["chapter_list"][1:]
        monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", r))
        assert c.get(f"/api/projects/{code}/kb-precheck").json()["decision"] is None
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert depth.tradeoff_state(db, p) is None
        row = db.scalar(select(ProjectConfig).where(ProjectConfig.project_id == p.id))
        assert row.snapshot.get("depth") == "standard"


def test_decide_reason_blocked_by_guard_is_audited(blocked):
    """#1139 遗留：决定理由被机密级检测拦下也要留审计（只记类别，不记原文），且不改卡状态。"""
    lead = create_user((PROJECT_LEAD,))
    code, mgr = _create(lead)
    with logged_in_client(app, mgr) as c:
        c.get(f"/api/projects/{code}/kb-precheck")
    with logged_in_client(app, lead) as c:
        r = c.post(f"/api/projects/{code}/kb-precheck/decide",
                   json={"choice": "go", "reason": "口令 password=Abcd!2345xyz"})
        assert r.status_code == 422
    with logged_in_client(app, mgr) as c:
        assert c.get(f"/api/projects/{code}/kb-precheck").json()["decision"]["state"] == "pending"
    rows = _audits(code, "project.kb_tradeoff.decide")
    blocked_rows = [d for res, d in rows if res == "blocked"]
    assert blocked_rows and blocked_rows[0].get("categories")
    assert "Abcd" not in json.dumps(rows, ensure_ascii=False)


def test_tradeoff_labels_match_design_1889() -> None:
    """issue 1889：取舍卡两个按钮按总成 6.8 第 4 条为“等补齐 / 不等，按勉强写”，不再出现“先开工”。"""
    from app.project import depth as dp

    assert dp.CHOICES == {"wait": "等补齐", "go": "不等，按勉强写"}
    src = "".join(Path(dp.__file__).with_name(n).read_text(encoding="utf-8") for n in ("depth.py", "kb_precheck.py", "my_tasks.py"))
    assert "先开工" not in src
