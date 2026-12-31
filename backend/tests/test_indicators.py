"""三期 F2①：指标精简版 10 项 + 自动发布率、人工分钟 / 百条、国标内容引用（单列）与看板 v1。

只出数字，不出项目代号、标题、正文；只给咨询业务负责人。"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import (AgentRun, Deliverable, DeliverableSection, Evidence, Job, JudgmentEvent, KbItem, KbVersion,
                        Project, SectionVersion, SignOff)
from app.core import audit
from app.services import indicators

from .conftest import create_user, logged_in_client
from .test_kb_citations import library  # noqa: F401  （依据原文：示范引用法第一、二条，GB/T 99998-2029 条款目录）

NOW = datetime.now(timezone.utc)
KEYS = {"qualified_deliverables", "fabricated_clauses", "gb_citations", "eval_accuracy", "gate_first_pass",
        "advice_edit_magnitude", "client_review_rounds", "draft_hours", "fact_sheet_edit_rate",
        "effective_citations", "expert_on_time", "auto_publish_rate", "human_minutes_per_100", "agent_runs",
        "archive_candidates"}   # 六期 B80


def _sign(db, p: Project, code: str, titles_bodies: list[tuple[str, str]], flow: list[str]) -> Deliverable:
    d = Deliverable(code=code, title=f"{code} 示范", status="signed", revision=len(titles_bodies))
    p.deliverables.append(d)
    db.flush()
    versions = {}
    for seq, (title, body) in enumerate(titles_bodies, start=1):
        s = DeliverableSection(deliverable_id=d.id, seq=seq, title=title, current_version=1, created_by="t")
        db.add(s)
        db.flush()
        db.add(SectionVersion(section_id=s.id, version=1, body=body, char_count=len(body), body_sha="x", author="t",
                              agent_code="writer", created_at=NOW - timedelta(hours=2)))
        versions[str(seq)] = 1
    for action in flow:
        db.add(SignOff(project_id=p.id, deliverable_id=d.id, action=action, revision=d.revision, versions=versions,
                       actor="t", created_at=NOW - timedelta(hours=1)))
    db.flush()
    return d


def _project(db) -> Project:
    p = Project(code=f"MET-{secrets.token_hex(3).upper()}", service="SOC 运营体系设计", industry="银行",
                tier="standard")
    db.add(p)
    db.flush()
    db.add(Evidence(project_id=p.id, code="O-01", kind="observation", seq=1, title="值班室", content="大屏两块",
                    char_count=4, created_by="t", created_at=NOW - timedelta(hours=12)))
    return p


def _by_key(rep: dict) -> dict:
    return {m["key"]: m for m in rep["metrics"]}


def test_deliverable_metrics(library):  # noqa: F811
    with SessionLocal() as db:
        doc_id = db.scalar(select(KbItem.doc_id).join(KbVersion, KbVersion.id == KbItem.current_version_id).where(
            KbItem.retired.is_(False), KbItem.doc_type == "SRC", KbVersion.title.like("%示范引用法%第二条%")))
        assert doc_id
        p = _project(db)
        # D1：一次通过，但编了条款号（示范引用法没有第九条），另引了一处国标
        _sign(db, p, "D1", [("现状", "依照《示范引用法》第九条处理 [O-01]。"),
                            ("整改建议", "按 GB/T 99998-2029 8.1.4.1 做身份鉴别。")], ["submit", "sign"])
        # D2：干净，但被退回过一次
        _sign(db, p, "D2", [("差距", "值班台无交接记录 [O-01]。")], ["submit", "return", "submit", "sign"])
        # D3：干净、一次通过，引用知识条目
        _sign(db, p, "D3", [("整改建议", f"按《示范引用法》第二条落实 [O-01]【依据｜{doc_id}】。")],
              ["submit", "sign"])
        sec = db.scalar(select(DeliverableSection).join(Deliverable).where(
            Deliverable.project_id == p.id, Deliverable.code == "D1", DeliverableSection.seq == 2))
        db.add_all([JudgmentEvent(project_id=p.id, kind="edit", deliverable_code="D1", section_seq=2,
                                  category="moderate", magnitude=0.4, created_at=NOW),
                    JudgmentEvent(project_id=p.id, kind="edit", deliverable_code="D1", section_seq=1,
                                  category="light", magnitude=0.1, created_at=NOW)])
        assert sec is not None
        db.commit()
        rep = indicators.compute(db, NOW - timedelta(days=1), NOW + timedelta(minutes=1), project_ids=[p.id])
    m = _by_key(rep)
    assert set(m) == KEYS
    assert m["gate_first_pass"]["value"] == round(2 / 3, 4) and m["gate_first_pass"]["detail"]["signed"] == 3
    assert m["fabricated_clauses"]["detail"]["deliverables"] == 1 and m["fabricated_clauses"]["status"] == "breach"
    assert m["fabricated_clauses"]["redline"] is True
    assert m["gb_citations"]["value"] == 1
    assert m["qualified_deliverables"]["value"] == 1                 # 只有 D3：D1 编造条款号，D2 被退回过
    assert m["effective_citations"]["value"] == 1
    assert m["advice_edit_magnitude"]["value"] == 0.4                # 只算建议类章节
    assert m["advice_edit_magnitude"]["detail"]["all_sections"] == 0.25
    assert m["draft_hours"]["value"] == 10.0                         # 最后一份证据到初稿齐
    sr = rep["series"]                                               # 六期 A143：经营盘的分段趋势，同一份数据现算
    assert len(sr["buckets"]) == len(sr["qualified_cum"]) == len(sr["first_pass"]) == len(sr["draft_hours"]) >= 2
    assert sr["qualified_cum"][-1] == 1 and sr["qualified_cum"] == sorted(sr["qualified_cum"])
    assert sr["first_pass"][-1] == round(2 / 3, 4) and sr["draft_hours"][-1] == 10.0
    for k in ("client_review_rounds", "fact_sheet_edit_rate", "expert_on_time"):
        assert m[k]["status"] == "na" and m[k]["value"] is None and m[k]["note"]
    text = json.dumps(rep, ensure_ascii=False)
    assert p.code not in text and "示范引用法" not in text and "值班台" not in text   # 不出项目代号和正文


def test_kb_and_eval_metrics(library):  # noqa: F811
    window = (datetime(2001, 1, 1, tzinfo=timezone.utc), datetime(2001, 2, 1, tzinfo=timezone.utc))
    with SessionLocal() as db:
        vs = db.scalars(select(KbVersion).join(KbItem, KbVersion.id == KbItem.current_version_id).where(
            KbItem.retired.is_(False), KbItem.doc_type == "SRC", KbVersion.title.like("%示范引用法%"))).all()[:2]
        assert len(vs) == 2
        saved = [(v.published_at, v.auto_review) for v in vs]
        vs[0].published_at, vs[0].auto_review = datetime(2001, 1, 5, tzinfo=timezone.utc), "platform"
        vs[1].published_at = datetime(2001, 1, 6, tzinfo=timezone.utc)
        db.commit()
        audit.record(db, actor="t", action="kb.eval_compare", result="allowed", passed=False, questions=10,
                     model="m", no_kb_accuracy=0.5, with_kb_accuracy=0.85, no_kb_fabricated=3, with_kb_fabricated=0)
        db.commit()
        try:
            m = _by_key(indicators.compute(db, *window, project_ids=[]))
        finally:
            for v, (at, ar) in zip(vs, saved):
                v.published_at, v.auto_review = at, ar
            # 补一条达标记录：最近一次对比评测未达标会暂停自动发布（compare.gate_reason），影响后面的用例
            audit.record(db, actor="t", action="kb.eval_compare", result="allowed", passed=True, questions=10,
                         model="m", no_kb_accuracy=0.5, with_kb_accuracy=0.95, no_kb_fabricated=0,
                         with_kb_fabricated=0)
            db.commit()
    assert m["auto_publish_rate"]["value"] == 0.5 and m["auto_publish_rate"]["detail"]["published"] == 2
    assert m["human_minutes_per_100"]["value"] is None
    assert m["human_minutes_per_100"]["detail"]["human_reviews_per_100"] == 200.0   # 每条人工两审（内容 + 合规）
    assert m["eval_accuracy"]["value"] == 0.85 and m["eval_accuracy"]["status"] == "breach"
    assert m["gate_first_pass"]["value"] is None and m["gate_first_pass"]["status"] == "na"   # 没有签署


def test_api_only_for_project_lead():
    lead = create_user(("consultant", "project_lead"), {})
    mgr = create_user(("consultant",), {})
    with logged_in_client(app, lead) as c:
        r = c.get("/api/indicators?days=30")
        assert r.status_code == 200
        body = r.json()
        assert set(_by_key(body)) == KEYS and body["days"] == 30
        assert isinstance(body["prev_qualified"], int)                         # 六期 A143：北极星与上一窗口比
        assert set(body["ledger"]) == {"auto", "manual", "spot_checks", "spot_errors"}   # 只要计数，不出条目
        assert set(body["kb_board"]) == {"sign_edit_rate", "feedback_flags", "zero_hit_proposals",
                                         "expert_agreement"}                 # 六期 A131：知识格八项里看板侧的数
        assert c.get("/api/indicators?days=0").status_code == 422
    with logged_in_client(app, mgr) as c:
        assert c.get("/api/indicators").status_code == 403


def test_agent_runs_count_only() -> None:
    """六期 #934：右上“查看 Agent 运行情况”去掉后，运行状态只在指标看板出一行计数（不铺列表、不出项目代号）。"""
    t0 = datetime(2001, 1, 1, tzinfo=timezone.utc)
    with SessionLocal() as db:
        p = _project(db)
        gone = _project(db)
        gone.deleted_at = t0
        db.add_all([Job(kind="kb.parse", status="failed", last_error="ValueError: x", created_at=t0),
                    Job(kind="kb.embed", status="done", created_at=t0),
                    Job(kind="evidence.parse", status="failed", project_code=p.code, created_at=t0),
                    Job(kind="kb.parse", status="failed", created_at=t0 - timedelta(days=3)),   # 窗外
                    AgentRun(project_id=p.id, status="failed", error="ModelUnavailable", created_by="t", created_at=t0),
                    AgentRun(project_id=p.id, status="done", created_by="t", created_at=t0),
                    AgentRun(project_id=gone.id, status="failed", created_by="t", created_at=t0)])   # 已删项目不计
        db.commit()
        rep = indicators.compute(db, t0, t0 + timedelta(days=1))
    m = _by_key(rep)["agent_runs"]
    assert m["category"] == "运行" and m["value"] == 3 and m["status"] == "trend"
    assert m["detail"] == {"jobs": 3, "jobs_failed": 2, "kb_failed": 1, "runs": 2, "runs_failed": 1}
    assert p.code not in json.dumps(rep, ensure_ascii=False)


def test_series_buckets() -> None:
    """六期 A143：时间窗切成至多 12 段；累计线单调，比例与中位数按段算，空段给 None。"""
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    sr = indicators.series(t0, t0 + timedelta(days=90),
                           [(t0 + timedelta(days=1), True, True), (t0 + timedelta(days=2), False, False),
                            (t0 + timedelta(days=80), True, True)],
                           [(t0 + timedelta(days=85), 4.0), (t0 + timedelta(days=86), 6.0)])
    assert len(sr["buckets"]) == 12
    assert sr["qualified_cum"][0] == 1 and sr["qualified_cum"][-1] == 2
    assert sr["first_pass"][0] == 0.5 and sr["first_pass"][5] is None
    assert sr["draft_hours"][-1] == 5.0 and sr["draft_hours"][0] is None
    assert len(indicators.series(t0, t0 + timedelta(days=7), [], [])["buckets"]) == 7


def test_kb_board_counts_only() -> None:
    """六期 A131：知识格“顾问反馈”按窗内“过时 / 不对”计数（已删项目不计），专家一致率窗内无抽检给空，零命中提议复用 B72。"""
    from sqlalchemy import select as sel

    from app.models import KnowledgeFeedback, User

    t0 = datetime(2001, 3, 1, tzinfo=timezone.utc)
    name = create_user()[0]
    with SessionLocal() as db:
        p, gone = _project(db), _project(db)
        gone.deleted_at = t0
        uid = db.scalar(sel(User.id).where(User.username == name))
        for i, (proj, rating, at) in enumerate([(p, "outdated", t0), (p, "wrong", t0), (p, "useful", t0),
                                                 (gone, "wrong", t0), (p, "wrong", t0 - timedelta(days=40))]):
            db.add(KnowledgeFeedback(project_id=proj.id, user_id=uid, doc_id=f"KB-A131-{i}", surface="review",
                                     ref_id=900 + i, rating=rating, created_at=at, updated_at=at))
        db.flush()
        b = indicators.kb_board(db, t0 - timedelta(days=1), t0 + timedelta(days=1))
        db.rollback()
    assert b["feedback_flags"] == 2
    assert b["expert_agreement"] is None
    assert isinstance(b["zero_hit_proposals"], int)
    assert b["sign_edit_rate"] is None                     # 窗内没有签署记录
    assert "KB-A131" not in str(b) and p.code not in str(b)


def test_agent_results_by_agent() -> None:
    """六期 A221（总成 v3.2 7.3）：Agent 运行结果按名册 9 个列运行次数、成功率、平均耗时、异常数；只出数字。"""
    from app.models import LlmUsage

    t0 = datetime(2002, 3, 1, tzinfo=timezone.utc)

    def u(code: str, status: str = "ok", ms: int = 1000, at: datetime = t0) -> LlmUsage:
        return LlmUsage(at=at, username="t", project_code="BANK-A-01", level="standard", agent_code=code,
                        model="m", status=status, latency_ms=ms)
    with SessionLocal() as db:
        db.add_all([u("qa-reviewer", ms=2000), u("qa-reviewer", ms=4000), u("qa-reviewer", "error", 6000),
                    u("qa-reviewer", "blocked", 0),
                    u("consultant-lead", ms=3000), u("delivery-pm", ms=5000),        # 旧代号并进咨询协调
                    u("kb-builder", at=t0 - timedelta(days=1)),                      # 窗外
                    u("", ms=9000), u("sanitizer", ms=9000)])                       # 无 Agent、名册外不列
        db.commit()
        rows = indicators.agent_results(db, t0, t0 + timedelta(days=7))
    assert [r["name"] for r in rows] == ["咨询协调", "调研访谈", "依据与差距分析", "方案与制度设计", "报告与客户沟通",
                                         "质量评审", "知识采集", "知识建设与萃取", "知识审核"]
    by = {r["code"]: r for r in rows}
    assert by["qa-reviewer"] == {"code": "qa-reviewer", "name": "质量评审", "runs": 4, "success_rate": 0.5,
                                 "avg_seconds": 3.0, "anomalies": 2}
    assert by["consult-coordinator"]["runs"] == 2 and by["consult-coordinator"]["avg_seconds"] == 4.0
    assert by["kb-builder"] == {"code": "kb-builder", "name": "知识建设与萃取", "runs": 0, "success_rate": None,
                                "avg_seconds": None, "anomalies": 0}
    assert "BANK-A-01" not in json.dumps(rows, ensure_ascii=False)


def test_agent_results_in_api_seven_days() -> None:
    """A221：随指标看板接口返回、权限沿用看板（只给业务负责人），固定近 7 天，不随时间窗变。"""
    lead = create_user(("consultant", "project_lead"), {})
    mgr = create_user(("consultant",), {})
    with logged_in_client(app, lead) as c:
        body = c.get("/api/indicators?days=90").json()
        assert body["agent_results"]["days"] == 7 and len(body["agent_results"]["rows"]) == 9
    with logged_in_client(app, mgr) as c:
        assert c.get("/api/indicators?days=7").status_code == 403
