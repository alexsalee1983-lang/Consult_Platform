"""六期 A121：㉑ 复盘与沉淀（docs/项目交付整体框架.md v0.3 第 ㉑ 步、示意 36）。

- 结项清单的复盘区显示：实际周期（对计划）、签字前改动率（读 B73 kb.sign_calibration 已记的数，不重算）、变更单数；
- 去标识候选除改稿差异（实践样例）外，加题库改写（A105 调研准备里人工改过的题面，A105 合并后生效）；
- 一两句心得选填，随候选一并经投料箱交知识审核（不新开入库通道）；只有心得也可提交；审计只记长度。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

from sqlalchemy import select

from app.core import audit
from app.core.db import SessionLocal
from app.kb import sign_calibration
from app.models import AuditLog, ChangeOrder, Project

from .test_retro import _seed_signed_d4, _u, pm, s3  # noqa: F401  （夹具复用）


def _seed_stats(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        p.created_at = datetime(2026, 1, 5, tzinfo=timezone.utc)
        p.early_start_on = None
        p.total_weeks = 4
        p.accepted_on = date(2026, 2, 9)          # 实际 35 天，计划 28 天 → 超 7 天
        db.add_all([ChangeOrder(project_id=p.id, request="加测一个分支机构", source="会议纪要", status="effective",
                                created_by="u"),
                    ChangeOrder(project_id=p.id, request="改报告格式", source="会上勾选", status="rejected",
                                created_by="u")])
        db.commit()
        ref = 123
        # 同一交付件重签只取最后一次：D4 先 0.9 后 (0.2, 0.4)；D5 0.6 → 三章平均 0.4
        audit.record(db, actor="pm", action=sign_calibration.ACTION, result="recorded", project_code=code,
                     ref=ref, deliverable="D4", chapters={"k1": ["writable", 0.9]})
        audit.record(db, actor="pm", action=sign_calibration.ACTION, result="recorded", project_code=code,
                     ref=ref, deliverable="D4", chapters={"k1": ["writable", 0.2], "k2": ["blocked", 0.4]})
        audit.record(db, actor="pm", action=sign_calibration.ACTION, result="recorded", project_code=code,
                     ref=456, deliverable="D5", chapters={"k3": ["writable", 0.6]})


def test_closeout_shows_cycle_edit_rate_and_change_orders(pm):  # noqa: F811
    code, c, m = pm
    _seed_stats(code)
    for client in (c, m):                                     # 成员都能看
        s = client.get(f"/api/projects/{code}/closeout").json()["retro_summary"]
        assert s["cycle"]["planned_days"] == 28 and s["cycle"]["actual_days"] == 35
        assert s["cycle"]["delta_days"] == 7 and s["cycle"]["end_source"] == "accepted"
        assert s["cycle"]["plan_source"]
        assert s["edit_rate"]["rate"] == 0.4 and s["edit_rate"]["chapters"] == 3
        assert {d["code"]: d["rate"] for d in s["edit_rate"]["deliverables"]} == {"D4": 0.3, "D5": 0.6}
        assert s["change_orders"] == {"total": 2, "effective": 1}


def test_edit_rate_none_without_b73_records(pm):  # noqa: F811
    code, c, _ = pm
    s = c.get(f"/api/projects/{code}/closeout").json()["retro_summary"]
    assert s["edit_rate"]["rate"] is None and s["edit_rate"]["chapters"] == 0
    assert s["change_orders"]["total"] == 0 and s["cycle"]["end_source"] == "today"


def test_note_goes_with_candidates_to_intake(pm, s3):  # noqa: F811
    code, c, _ = pm
    _seed_signed_d4(code)
    assert c.post(_u(code, "preview")).status_code == 200
    r = c.post(_u(code, "submit"), json={"items": [], "note": f"{code} 夜班交接要提前一周约"})
    assert r.status_code == 200, r.text
    data = next(v for v in s3.values()).decode("utf-8")
    assert "## 心得" in data and "夜班交接要提前一周约" in data and code not in data
    with SessionLocal() as db:
        log = db.scalar(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "project.retro_submit",
                                               AuditLog.result == "allowed"))
        d = json.loads(log.detail)
        assert d["note_len"] > 0 and "夜班" not in log.detail


def test_note_too_long_or_confidential_rejected(pm, s3):  # noqa: F811
    code, c, _ = pm
    _seed_signed_d4(code)
    assert c.post(_u(code, "preview")).status_code == 200
    assert c.post(_u(code, "submit"), json={"items": [], "note": "长" * 201}).status_code == 422
    assert c.post(_u(code, "submit"), json={"items": [], "note": "管理员口令 password=Admin@12345"}).status_code == 422
    assert c.post(_u(code, "submit"), json={"items": [], "note": "  "}).status_code == 422   # 什么都没选


def test_survey_rewrite_candidates_when_a105_present(pm):  # noqa: F811
    """A105（调研准备工作清单）合并后：人工改过的题面作为“题库改写”候选；未合并时跳过。"""
    import pytest

    survey_models = pytest.importorskip("app.models.survey")
    item_cls = getattr(survey_models, "SurveyPrepItem", None)
    if item_cls is None:
        pytest.skip("A105 未合并")
    code, c, _ = pm
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add_all([
            item_cls(project_id=p.id, kind="question", code="Q1", origin="standard", control="8.1.4.1",
                     std_text="是否有安全管理制度？", text=f"{code} 是否有覆盖夜班的安全管理制度？"),
            item_cls(project_id=p.id, kind="question", code="Q2", origin="standard", std_text="未改的题",
                     text="未改的题"),
            item_cls(project_id=p.id, kind="question", code="Q3", origin="standard", std_text="Agent 改的",
                     text="Agent 改写待核对", rewritten=True),
        ])
        db.commit()
    items = c.post(_u(code, "preview")).json()["items"]
    rw = [i for i in items if i["kind_name"] == "题库改写"]
    assert len(rw) == 1 and "覆盖夜班" in rw[0]["text"] and code not in rw[0]["text"]
    assert "是否有安全管理制度" in rw[0]["text"]


def test_edit_rate_skips_malformed_records(pm):  # noqa: F811
    """坏记录（详情不是 JSON、章节值缺改动率或不是数字）跳过，不报错；只有坏章节的交付件不计入。"""
    code, c, _ = pm
    with SessionLocal() as db:
        db.add(AuditLog(actor="pm", project_code=code, action=sign_calibration.ACTION, result="recorded",
                        detail="{坏 JSON"))
        db.commit()
        audit.record(db, actor="pm", action=sign_calibration.ACTION, result="recorded", project_code=code,
                     ref=1, deliverable="D6", chapters={"k1": ["writable"], "k2": ["writable", "不是数"]})
        audit.record(db, actor="pm", action=sign_calibration.ACTION, result="recorded", project_code=code,
                     ref=2, deliverable="D7", chapters={"k1": ["writable", 0.5], "k2": None})
        db.commit()
    s = c.get(f"/api/projects/{code}/closeout").json()["retro_summary"]["edit_rate"]
    assert s["rate"] == 0.5 and s["chapters"] == 1
    assert s["deliverables"] == [{"code": "D7", "rate": 0.5}]
