"""五期 B32：专家校准——专家与 Agent 判断一致率与 Cohen's kappa（不建表、不调模型）。

- kappa 公式、退化情形（一方只给一种判断）、空集；
- 黄金样例基线 YAML 只收标签，坏条目跳过；
- 配对来源：知识审核（Agent 结论 × 专家内容审核 / 抽检）、阻断、事实抽检（审计）；
- 达标放宽、不达标收紧、配对不足照旧、比例为 0 不动；接 survey.spot_rate 与知识审核 Agent 抽检比例；
- 结果只进知识健康度看板 /api/kb/stats，只有计数。
"""
import uuid

from sqlalchemy import select

from app.core import audit
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import agent_review as ar
from app.kb.items import ItemMeta, VersionContent, create_item
from app.main import app
from app.models import KbReview
from app.project import survey
from app.services import automation_ledger as al
from app.services import calibration as cal

from .conftest import create_user, logged_in_client


def _golden(tmp_path, items: list) -> str:
    import yaml
    p = tmp_path / "golden.yaml"
    p.write_text(yaml.safe_dump(items, allow_unicode=True), encoding="utf-8")
    return str(p)


def _balanced(n_agree: int, n_disagree: int, category: str = "finding") -> list[dict]:
    out = []
    for i in range(n_agree):
        lab = "符合" if i % 2 else "不符合"
        out.append({"id": f"G-{i}", "category": category, "agent": lab, "expert": lab})
    for i in range(n_disagree):
        a, e = ("符合", "不符合") if i % 2 else ("不符合", "符合")
        out.append({"id": f"D-{i}", "category": category, "agent": a, "expert": e})
    return out


def test_kappa_formula_and_edges():
    pairs = [("y", "y")] * 20 + [("y", "n")] * 5 + [("n", "y")] * 10 + [("n", "n")] * 15
    k = cal.kappa(pairs)
    assert k == {"n": 50, "agreement": 0.7, "kappa": 0.4}
    assert cal.kappa([]) == {"n": 0, "agreement": None, "kappa": None}
    assert cal.kappa([("y", "y")] * 5)["kappa"] == 1.0          # 全一致、一方只给一种判断
    assert cal.kappa([("y", "y"), ("y", "n")])["kappa"] == 0.0   # Agent 只给一种判断 → 0


def test_golden_baseline_only_labels(tmp_path):
    path = _golden(tmp_path, [{"id": "G1", "category": "review", "agent": "pass", "expert": "fail"},
                              {"id": "G2", "category": "未知", "agent": "pass", "expert": "pass"},
                              {"id": "G3", "category": "fact", "agent": "yes"}, "坏条目"])
    g = cal.golden_pairs(path)
    assert g["review"] == [("pass", "fail")] and g["fact"] == []
    assert cal.golden_pairs(str(tmp_path / "没有.yaml"))["review"] == []
    assert all(v == [] for v in cal.golden_pairs("").values())


def test_adjust_relax_tighten_and_na(tmp_path, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(cal, "_judgment_pairs", lambda db: {"finding": [], "card": []})
    with SessionLocal() as db:
        monkeypatch.setattr(s, "calibration_golden_path", _golden(tmp_path, _balanced(30, 0)))
        assert cal.adjust(db, "finding", 0.2) == 0.1                       # kappa 1 ≥ 0.6，乘 0.5
        assert cal.adjust(db, "finding", 0.0) == 0.0                       # 关抽检时不动
        monkeypatch.setattr(s, "calibration_relax", 0.25)                  # 阈值是配置
        assert cal.adjust(db, "finding", 0.2) == 0.05
        monkeypatch.setattr(s, "calibration_golden_path", _golden(tmp_path, _balanced(15, 15)))
        assert cal.adjust(db, "finding", 0.2) == 0.4                       # kappa 0 < 0.4，乘 2
        assert cal.adjust(db, "finding", 0.8) == 1.0                       # 封顶 1
        monkeypatch.setattr(s, "calibration_golden_path", _golden(tmp_path, _balanced(10, 0)))
        assert cal.adjust(db, "finding", 0.2) == 0.2                       # 不足 20 对照旧
        monkeypatch.setattr(s, "calibration_min_pairs", 10)
        assert cal.adjust(db, "finding", 0.2) == 0.05                      # 放宽系数仍是上面改的 0.25


def _kb_version(agent_decision: str, issues: list[dict], expert_role: str, expert_decision: str) -> None:
    with SessionLocal() as db:
        m = ItemMeta(layer="L2", domain="OPS", product="SOC", doc_type="TPL", stage="设计", capabilities=["运营"],
                     knowledge_kind="practice")
        c = VersionContent(title=f"校准示范{uuid.uuid4().hex[:6]}", body="## 做法\n\n示范步骤。", source_type="expert",
                           source_detail="专家萃取：示范", ref_document="示范制度")
        v = create_item(db, m, c, created_by="author-b32")
        db.flush()
        db.add(KbReview(version_id=v.id, reviewer="agent:kb-reviewer", review_role="agent", decision=agent_decision,
                        findings={"issues": issues}))
        db.add(KbReview(version_id=v.id, reviewer="expert-b32", review_role=expert_role, decision=expert_decision))
        db.commit()


def test_live_pairs_from_kb_reviews_and_spot_checks():
    with SessionLocal() as db:
        before = cal.live_pairs(db)
    _kb_version("approve", [], "content", "approve")
    _kb_version("flag", [{"severity": "阻断", "text": "x"}], "sample", "reject")
    _kb_version("approve", [], "compliance", "reject")                  # 合规审核不算专家内容判断
    with SessionLocal() as db:
        audit.record(db, actor="pm-b32", action="survey.spot_check", result="failed", project_code="B32-X")
        after = cal.live_pairs(db)
    assert len(after["review"]) - len(before["review"]) == 2
    assert after["review"][:2] == [("fail", "fail"), ("pass", "pass")]
    assert after["block"][:2] == [("block", "block"), ("ok", "ok")]
    assert after["fact"][0] == ("yes", "no")
    assert len(after["fact"]) == len(before["fact"]) + 1


def test_hooks_survey_spot_rate_agent_sample_and_ledger(monkeypatch):
    monkeypatch.setattr(cal, "category_factor", lambda db, c: {"fact": 0.5, "review": 2.0}.get(c, 1.0))
    s = get_settings()
    monkeypatch.setattr(s, "survey_spot_rate", 0.1)
    monkeypatch.setattr(s, "kb_sample_rate_agent", 0.2)
    monkeypatch.setattr(ar.autopublish, "sample_stats", lambda db, kind: {"checked": 0, "failed": 0, "fail_max": 0.1})
    monkeypatch.setattr(al, "spot_state", lambda v, base: {"rate": base, "state": "normal", "streak": 0})
    with SessionLocal() as db:
        assert survey.spot_rate(db, None) == 0.05
        assert ar.sample_rate(db) == 0.4
        assert al.adaptive_spot_rate(db, 0.1)["rate"] == 0.05
        monkeypatch.setattr(al, "spot_state", lambda v, base: {"rate": 1.0, "state": "tight", "streak": 0})
        assert al.adaptive_spot_rate(db, 0.1)["rate"] == 1.0           # 退回人工时不因校准放宽


def test_stats_api_has_calibration_counts_only():
    expert = logged_in_client(app, create_user(("knowledge_expert",)))
    body = expert.get("/api/kb/stats").json()["calibration"]
    cats = {c["category"]: c for c in body["categories"]}
    assert set(cats) == set(cal.CATEGORIES)
    assert {"baseline", "live", "n", "agreement", "kappa", "verdict", "factor", "label"} <= set(cats["review"])
    assert body["thresholds"] == {"kappa_ok": 0.6, "kappa_low": 0.4, "min_pairs": 20}
    consultant = logged_in_client(app, create_user(("consultant",)))
    assert "calibration" not in consultant.get("/api/kb/stats").json()   # A51：顾问只读计数


def test_no_project_codes_in_summary():
    with SessionLocal() as db:
        audit.record(db, actor="pm-b32", action="survey.spot_check", result="ok", project_code="B32-SECRET")
        out = str(cal.summary(db))
        assert "B32-SECRET" not in out
        assert db.scalar(select(KbReview.id).limit(1)) is not None
