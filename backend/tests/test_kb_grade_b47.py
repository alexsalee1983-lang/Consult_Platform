"""五期 B47：知识分级自动升降（docs/交付链人机分工与页面.md 第九节 7，在四期 B43 app/kb/grade.py 上改）。

AI 基线（候选，待专家复核）→ 专家认可（可用）→ 多项目验证（推荐：≥ 3 个项目采纳且未被推翻，自动升级）；
常被改写（顾问保留引用但中改大改）、推翻（顾问删掉引用，≥ 2 个项目）或标“不对”的自动降一级并进复审。
专家认可过的 AI 基线经多项目验证也能升“推荐”；没认可的仍封顶“候选”。只看计数，不读正文到日志。"""
import secrets

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import grade, recheck
from app.kb import review as rv
from app.models import KbItem, KbVersion

from .test_kb_feedback import _project, _publish, _write, people  # noqa: F401 - people 是 fixture


def _v(**kw) -> KbVersion:
    v = KbVersion(deid_status=kw.pop("deid_status", "not_needed"), single_review=kw.pop("single_review", False),
                  sample_state="none", recheck_state="none")
    v.reviews = []
    return v


S = grade.Signals


@pytest.mark.parametrize(("cur", "sig", "kw", "want"), [
    ("usable", S(citations=20, adoption=0.9, useful=5), {}, ("usable", False)),                # 引用多但没过多项目验证
    ("usable", S(citations=6, adoption=1.0, adopted_projects=3), {}, ("recommended", False)),   # 多项目验证
    ("candidate", S(citations=6, adoption=1.0, adopted_projects=3), {}, ("usable", False)),     # 一次最多升一级
    ("usable", S(citations=6, adoption=0.8, adopted_projects=3, overturned_projects=1), {}, ("usable", False)),  # 被推翻过
    ("usable", S(citations=6, adoption=1.0, adopted_projects=3, wrong=1), {}, ("usable", False)),  # 被标过不对
    ("usable", S(citations=6, adoption=1.0, rewritten=3), {}, ("candidate", True)),              # 常被改写 → 降级复审
    ("recommended", S(citations=6, adoption=0.6, overturned_projects=2), {}, ("usable", True)),  # 常被推翻
    ("recommended", S(outdated=1, wrong=1), {}, ("usable", True)),                               # 标不对 → 降级复审
    ("usable", S(citations=6, adoption=1.0, adopted_projects=3), {"deid_status": "virtual"}, ("candidate", False)),
])
def test_next_grade_b47(cur, sig, kw, want):
    assert grade.next_grade(cur, _v(**kw), sig) == want


def test_expert_endorsed_ai_baseline_can_be_validated(monkeypatch):
    monkeypatch.setattr(rv, "expert_confirmed", lambda v: True)
    sig = S(citations=6, adoption=1.0, adopted_projects=3)
    assert grade.next_grade("usable", _v(deid_status="virtual"), sig) == ("recommended", False)
    assert grade.next_grade("candidate", _v(deid_status="virtual"), S(citations=3, adoption=1.0)) == ("usable", False)


def _grade(doc_id: str, value: str | None = None) -> tuple[str, str]:
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
        if value is not None:
            item.grade = value
            db.commit()
        v = db.get(KbVersion, item.current_version_id)
        return item.grade, v.recheck_state


def test_scan_multi_project_validation_and_rewrite(people):  # noqa: F811
    tag = secrets.token_hex(3)
    ok, gone, redo = (_publish(people, f"B47-{k}-{tag}") for k in ("ok", "gone", "redo"))
    long = "现状与差距说明。" * 20
    for _ in range(3):
        code, member = _project()
        _write(code, member, 1, f"{long} [{ok}] [{gone}] [{redo}]", agent="report-writer")
        _write(code, member, 1, f"{long}（顾问微调） [{ok}] [{redo}]")          # 删掉 gone：推翻
        _write(code, member, 2, f"建议 [{redo}]。", agent="report-writer")
        _write(code, member, 2, f"完全重写的建议，保留依据 [{redo}]，改成按本行业的做法逐条展开说明。")  # 改写
    with SessionLocal() as db:
        u = recheck.usage(db, grade.since())
        assert len(u[ok].adopted_projects()) >= 3 and not u[ok].projects
        assert len(u[gone].projects) >= 3 and not u[gone].adopted_projects()
        assert len(u[redo].rewritten) >= 3
    for d in (ok, gone, redo):
        _grade(d, "usable")
    with SessionLocal() as db:
        rep = grade.scan(db)
    assert ok in rep.up and _grade(ok)[0] == "recommended"
    assert gone in rep.down and _grade(gone) == ("candidate", "pending")
    assert redo in rep.down and _grade(redo) == ("candidate", "pending")
