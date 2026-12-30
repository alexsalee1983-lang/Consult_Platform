"""六期 #1230（D14）：收尾 › 复盘的客户回访固定 5 题（#2012 人日累积线数据下线）。

- 回访固定 5 题（专业度、交付件能直接用、响应与沟通、对日常工作的打扰 1～5 分；是否愿意推荐 是/否）；
- 由交付总监（咨询业务负责人角色）或项目经理登记；成员只能看，非成员 404；
- 只存评分与去标识要点（固定选项），不存客户原文：审计明细里没有任何自由文本；
- #2012（总成 9.2 人日全部下线）：复盘数字不再带人日。
"""
from __future__ import annotations

import json

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import AuditLog, ChangeOrder, Project

from .test_retro import pm  # noqa: F401  （夹具复用）

GOOD = {"scores": {"pro": 5, "usable": 4, "comm": 4, "burden": 4}, "recommend": True, "points": ["training"]}


def _u(code: str) -> str:
    return f"/api/projects/{code}/closeout/revisit"


def test_revisit_five_fixed_questions_in_closeout(pm):  # noqa: F811
    code, c, m = pm
    s = c.get(f"/api/projects/{code}/closeout").json()
    rv = s["revisit"]
    assert [q["key"] for q in rv["questions"]] == ["pro", "usable", "comm", "burden", "recommend"]
    assert rv["record"] is None and rv["can_edit"] is True
    assert m.get(f"/api/projects/{code}/closeout").json()["revisit"]["can_edit"] is False


def test_manager_records_scores_member_forbidden(pm):  # noqa: F811
    code, c, m = pm
    assert m.post(_u(code), json=GOOD).status_code == 403
    r = c.post(_u(code), json=GOOD)
    assert r.status_code == 200, r.text
    rec = r.json()["record"]
    assert rec["scores"] == GOOD["scores"] and rec["recommend"] is True and rec["points"] == ["training"]
    assert rec["radar"] == [100, 80, 80, 80, 100]
    got = c.get(f"/api/projects/{code}/closeout").json()["revisit"]["record"]
    assert got["scores"] == GOOD["scores"]


def test_revisit_rejects_out_of_range_and_free_text(pm):  # noqa: F811
    code, c, _ = pm
    bad = {**GOOD, "scores": {**GOOD["scores"], "pro": 6}}
    assert c.post(_u(code), json=bad).status_code == 422
    assert c.post(_u(code), json={**GOOD, "points": ["某银行说报告太长"]}).status_code == 422
    assert c.post(_u(code), json={**GOOD, "scores": {"pro": 5}}).status_code == 422


def test_revisit_audit_has_no_free_text(pm):  # noqa: F811
    code, c, _ = pm
    c.post(_u(code), json=GOOD)
    with SessionLocal() as db:
        d = json.loads(db.scalar(select(AuditLog.detail).where(AuditLog.project_code == code,
                                                               AuditLog.action == "closeout.revisit")))
    assert set(d) <= {"scores", "recommend", "points"}


def test_retro_summary_has_no_mandays(pm):  # noqa: F811
    code, c, _ = pm
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(ChangeOrder(project_id=p.id, request="加一份制度", source="会议纪要", status="effective",
                           created_by="u", days=6))
        db.commit()
    s = c.get(f"/api/projects/{code}/closeout").json()["retro_summary"]
    assert "mandays" not in s and set(s) == {"cycle", "edit_rate", "change_orders", "rework", "backflow"}   # #2432 加两项
    assert "人日" not in c.get(f"/api/projects/{code}/retro/answers").text


def test_archive_counts(pm):  # noqa: F811
    code, c, _ = pm
    a = c.get(f"/api/projects/{code}/closeout").json()["archive"]
    assert set(a) == {"deliverables_signed", "deliverables_total", "sign_proofs", "exports"}
    assert a["sign_proofs"] == 0 and a["exports"] == 0
