"""六期 A125（#1091）：变更登记册——任意页“记为变更”登记 → 项目经理三选一判定 → 正式变更出变更单 → 签回后基线升版。

虚拟客户数据；项目用 test_deliverables._new_project 现建。规则在 app/project/requirements.py。
"""
from io import BytesIO
from typing import Any

from docx import Document
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog, ChangeOrder, Customization, Project

from .test_requirements_a73 import _clients

ASK = "风险部提出增加数据安全考核办法"


def _reg(c, code: str, **kw) -> Any:
    body = {"request": ASK, "kind": "extra", "origin": "方案取舍", "duration_days": 6, "commercial": True,
            "affects": ["D6"], **kw}
    return c.post(f"/api/projects/{code}/change-orders", json=body)


def _decide(c, code: str, oid: int, decision: str) -> Any:
    return c.post(f"/api/projects/{code}/change-orders/{oid}/decide", json={"decision": decision})


def test_any_member_registers_change_without_raw_text_in_audit():
    code, member, pm = _clients()
    r = _reg(member, code)
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["status"] == "draft" and o["reg_code"].startswith("BG-") and o["source"] == "记为变更"
    assert o["kind_name"] == "客户额外需求" and o["origin"] == "方案取舍" and o["impact"]["duration_days"] == 6
    assert o["allowed_actions"] == [] and "项目经理" in o["blocked_reason"]
    assert _reg(member, code).json()["id"] == o["id"]                  # 同一条未处理的不重复登记
    lst = pm.get(f"/api/projects/{code}/change-orders").json()
    assert [i["id"] for i in lst["items"]] == [o["id"]]
    assert set(lst["items"][0]["allowed_actions"]) >= {"clarify", "adjust", "formal", "reject"}
    assert lst["summary"]["counts"]["draft"] == 1 and lst["summary"]["duration_pending"] == 6
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "change_order.create",
                                              AuditLog.project_code == code)).one()
        assert "考核" not in (a.detail or "") and "方案取舍" not in (a.detail or "")


def test_register_validation_and_guard():
    code, member, _ = _clients()
    assert _reg(member, code, kind="other").status_code == 422
    assert _reg(member, code, affects=["D99"]).status_code == 422
    assert _reg(member, code, request=" ").status_code == 422
    assert _reg(member, code, duration_days=1000).status_code == 422
    r = _reg(member, code, request="客户给了 VPN 口令 password=Abc12345! 用于远程访谈")
    assert r.status_code == 422 and "Abc12345" not in r.text
    with SessionLocal() as db:
        pid = db.scalars(select(Project.id).where(Project.code == code)).one()
        assert db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == pid)).all() == []


def test_clarify_only_records_and_does_not_block_closeout():
    code, member, pm = _clients()
    o = _reg(member, code, request="中期汇报会改在周四", kind="time", duration_days=0, commercial=False, affects=[]).json()
    r = _decide(pm, code, o["id"], "clarify")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["status"] == "recorded" and b["verdict_name"] == "范围内澄清" and b["allowed_actions"] == []
    s = pm.get(f"/api/projects/{code}/change-orders").json()["summary"]
    assert s["counts"]["recorded"] == 1 and s["duration_effective"] == 0 and s["baseline"] == 1


def test_adjust_in_scope_counts_duration_without_customization_for_staff_change():
    code, member, pm = _clients()
    o = _reg(member, code, request="顾问 01-20～01-24 请假，制度包第 2 轮后移", kind="staff", duration_days=1,
             commercial=False, affects=[]).json()
    b = _decide(pm, code, o["id"], "adjust").json()
    assert b["status"] == "effective" and b["verdict"] == "adjust" and b["customization_id"] is None
    s = pm.get(f"/api/projects/{code}/change-orders").json()["summary"]
    assert s["duration_effective"] == 1 and s["baseline"] == 1 and s["series"][-1]["cum"] == 1


def test_over_contract_cannot_be_adjusted_only_formal():
    code, member, pm = _clients()
    o = _reg(member, code).json()
    r = _decide(pm, code, o["id"], "adjust")
    assert r.status_code == 409 and "正式变更" in r.json()["detail"]
    assert _decide(member, code, o["id"], "formal").status_code == 403


def test_formal_change_exports_order_then_signed_bumps_baseline():
    code, member, pm = _clients()
    o = _reg(member, code).json()
    url = f"/api/projects/{code}/change-orders/{o['id']}/export.docx"
    assert pm.get(url).status_code == 409                               # 未判正式变更不出变更单
    b = _decide(pm, code, o["id"], "formal").json()
    assert b["status"] == "agreement" and b["verdict_name"] == "正式变更"
    assert set(b["allowed_actions"]) == {"agreement_signed", "reject"}
    r = member.get(url)
    assert r.status_code == 200 and "wordprocessingml" in r.headers["content-type"]
    text = "\n".join(p.text for p in Document(BytesIO(r.content)).paragraphs)
    text += "\n".join(c.text for t in Document(BytesIO(r.content)).tables for row in t.rows for c in row.cells)
    assert f"CO-{o['id']}" in text and ASK in text and "v1 → v2" in text and "客户签认" in text
    for bad in ("测评结论", "认证结论"):
        assert bad not in text
    b = _decide(pm, code, o["id"], "agreement_signed").json()
    assert b["status"] == "effective" and b["baseline"] == 2 and b["customization_id"]
    with SessionLocal() as db:
        assert db.get(Customization, b["customization_id"]).source == "change"
        ex = db.scalars(select(AuditLog).where(AuditLog.action == "change_order.export",
                                               AuditLog.project_code == code)).one()
        assert "考核" not in (ex.detail or "") and "sha256" in (ex.detail or "")
    o2 = _reg(member, code, request="分行补 2 场访谈", kind="scope", duration_days=2, affects=[]).json()
    _decide(pm, code, o2["id"], "formal")
    assert _decide(pm, code, o2["id"], "agreement_signed").json()["baseline"] == 3
    s = pm.get(f"/api/projects/{code}/change-orders").json()["summary"]
    assert s["baseline"] == 3 and s["duration_effective"] == 8 and [x["cum"] for x in s["series"]] == [6, 8]
    assert s["week_new"] == 2 and s["conclusion"]


def test_legacy_confirm_sets_verdict():
    code, member, pm = _clients()
    o = _reg(member, code, request="D6 加一份值班手册", kind="deliverable", commercial=False).json()
    b = _decide(pm, code, o["id"], "confirm").json()
    assert b["status"] == "effective" and b["verdict"] == "adjust" and b["customization_id"]


def test_issue_1229_summary_gives_contract_duration_for_cumulative_chart():
    """A227 去人日：登记册图改为累计工期对照合同工期；合同没写起止日的合同工期为 0，人日口径不再出现在登记册接口。"""
    code, member, pm = _clients()
    s = pm.get(f"/api/projects/{code}/change-orders").json()["summary"]
    assert s["contract_duration"] == 0 and "contract_days" not in s


def test_issue_1333_baseline_check_column():
    """54-v4 f-change“对照基线”：超出合同的标超出（基线版本），人员变化为“—”，未带工期的时间变更是“合同未约定具体日期”，其余在档位范围内。"""
    code, member, pm = _clients()
    _reg(member, code)
    _reg(member, code, request="顾问请假一周", kind="staff", commercial=False, affects=[])
    _reg(member, code, request="中期汇报提前一周", kind="time", commercial=False, affects=[], duration_days=None)
    _reg(member, code, request="中期汇报后移两周", kind="time", commercial=False, weeks=2, affects=[], duration_days=None)
    _reg(member, code, request="分行补 1 场访谈", kind="scope", commercial=False, affects=[])
    got = {i["request"]: i["baseline_check"] for i in pm.get(f"/api/projects/{code}/change-orders").json()["items"]}
    assert got[ASK] == "超出（范围基线 v1 不含）"
    assert got["顾问请假一周"] == "—"
    assert got["中期汇报提前一周"] == "合同未约定具体日期"
    assert got["中期汇报后移两周"] == "影响合同工期（+14 天）"
    assert got["分行补 1 场访谈"] == "在档位范围内"
