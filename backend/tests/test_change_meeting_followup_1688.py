# ruff: noqa: F811 — 夹具 ledger 从 test_change_ledger_a227 复用
"""issue 1688（A232 v10 走查后续）：变更补影响说明、补签签回登记日期与签署人、中期会分工落库、月度例会议题确认排序落库。

存放：变更影响写回 change_orders 已有列；签回日期与签署人、会前分工与议题记在项目配置快照（不加迁移，同 gate0 先例）。
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.models import AuditLog

from .test_change_ledger_a227 import ASK, _decide, _reg, ledger  # noqa: F401 — 夹具复用

BASE = "/api/projects/{code}"


def _items(c, code: str) -> dict[int, dict]:
    return {o["id"]: o for o in c.get(f"/api/projects/{code}/change-orders").json()["items"]}


# ① CR 补影响说明
def test_member_amends_impact_of_open_change(ledger):
    code, c, m, _ = ledger
    o = _reg(m, code, duration_days=None, deliverables_add=[], deliverables_remove=[]).json()
    assert _items(c, code)[o["id"]]["impact"]["duration_days"] in (None, 0)
    r = m.post(f"/api/projects/{code}/change-orders/{o['id']}/impact",
               json={"duration_days": 4, "deliverables_add": ["数据安全考核办法"], "deliverables_remove": []})
    assert r.status_code == 200, r.text
    got = _items(c, code)[o["id"]]
    assert got["impact"]["duration_days"] == 4
    assert got["impact"]["deliverables"]["add"] == ["数据安全考核办法"]


def test_impact_amend_rejected_after_closed_and_guarded(ledger):
    code, c, m, _ = ledger
    o = _reg(m, code).json()
    url = f"/api/projects/{code}/change-orders/{o['id']}/impact"
    assert m.post(url, json={"duration_days": 99999}).status_code == 422
    assert m.post(url, json={"deliverables_add": ["口令 password=Abc12345!"]}).status_code == 422
    _decide(c, code, o["id"], "reject")
    assert m.post(url, json={"duration_days": 3}).status_code == 409


# ② 补签签回：签回日期与签署人（客户角色，不写姓名）
def test_agreement_signed_records_date_and_signer(ledger):
    code, c, m, _ = ledger
    o = _reg(m, code).json()
    _decide(c, code, o["id"], "formal")
    url = f"/api/projects/{code}/change-orders/{o['id']}/decide"
    future = (clock.today() + timedelta(days=3)).isoformat()
    assert c.post(url, json={"decision": "agreement_signed", "signed_on": future, "signer": "sponsor"}).status_code == 422
    assert c.post(url, json={"decision": "agreement_signed", "signed_on": "2026-12-01",
                             "signer": "王某"}).status_code == 422
    r = c.post(url, json={"decision": "agreement_signed", "signed_on": "2026-12-01", "signer": "security_head"})
    assert r.status_code == 200, r.text
    got = _items(c, code)[o["id"]]
    assert got["status"] == "effective"
    assert got["signed"] == {"on": "2026-12-01", "signer": "security_head", "signer_name": "安全负责人"}
    assert {"key": "security_head", "name": "安全负责人"} in c.get(f"/api/projects/{code}/change-orders").json()["signers"]


# ③ 中期会分工、④ 月度例会议题
def test_meeting_roles_persist_and_must_be_members(ledger):
    code, c, m, outsider = ledger
    url = f"/api/projects/{code}/meeting-prep/midterm"
    d = c.get(url).json()
    assert d["roles"] == {"lead": "", "scribe": "", "timer": ""}
    assert len(d["members"]) >= 2
    pm_name = d["members"][0]["username"]
    assert c.post(f"{url}/roles", json={"lead": pm_name, "scribe": "nobody-x", "timer": ""}).status_code == 422
    r = c.post(f"{url}/roles", json={"lead": pm_name, "scribe": pm_name, "timer": ""})
    assert r.status_code == 200, r.text
    assert m.get(url).json()["roles"]["lead"] == pm_name
    assert c.get(f"/api/projects/{code}/meeting-prep/nope").status_code == 404
    assert outsider.get(url).status_code == 404
    assert outsider.post(f"{url}/roles", json={"lead": ""}).status_code == 404


def test_monthly_agenda_draft_from_ledgers_then_confirm_order_save(ledger):
    code, c, m, _ = ledger
    _reg(m, code)                                   # 一条待判定变更 → 议题草稿带“变更登记册”来源
    url = f"/api/projects/{code}/meeting-prep/monthly"
    d = c.get(url).json()
    assert d["agenda_saved"] is False
    sources = {a["source"] for a in d["agenda"]}
    assert "变更登记册" in sources and "计划" in sources
    picked = list(reversed(d["agenda"]))[:2]
    r = c.post(f"{url}/agenda", json={"items": [{"text": a["text"], "source": a["source"]} for a in picked]})
    assert r.status_code == 200, r.text
    d2 = m.get(url).json()
    assert d2["agenda_saved"] is True
    assert [a["text"] for a in d2["agenda"]] == [a["text"] for a in picked]
    assert c.post(f"{url}/agenda", json={"items": [{"text": "口令 password=Abc12345!", "source": "手填"}]}).status_code == 422
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action.like("meeting.prep%"))).all()
        assert {a.action for a in logs} == {"meeting.prep_agenda"}
        assert all(ASK not in (a.detail or "") for a in logs)
