"""#1848（总成 v3.5 6.0 第 3 条 D3，负责人 12-16）：常见坑 PIT 属实践层，与异议应答 OBJ 同口径——
公开来源的走知识审核 Agent 先审、全过即发布、按第二级统计抽检，不依赖 KB_PREREVIEW_AUTO_PUBLISH 开关、不占专家工时；
有投毒标记或冻结的、来源为公司做法（非公开）的仍留人审，公司做法、黄金样例照旧拦（只用虚拟数据、模拟模型）。"""
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import agent_review, meta, prereview

from . import test_kb_agent_review as ar
from .test_kb_agent_review import PASS, _submitted

lib, model = ar.lib, ar.model
PIT_BODY = "## 现象\n\n日志源接入后未核对时钟同步，告警关联错位。\n\n## 规避做法\n\n接入验收时逐源核对 NTP 偏差。"
OFFICIAL = "公开资料：https://law.example.gov.cn/p1848/1"


def _pit(db, author, law, **extra):
    return _submitted(db, db.merge(author), law, PIT_BODY, doc_type="PIT", title="日志源时钟不同步",
                      summary="公开通报中的常见坑", **extra)


def test_pit_is_second_level_like_obj() -> None:
    assert "PIT" in agent_review.TYPES and "OBJ" in agent_review.TYPES
    assert set(agent_review.PREREVIEW_TYPES) == {"TPL", "POL"}


def test_public_pit_autopublishes_and_samples_without_switch(lib, model, monkeypatch):
    (author, *_), law = lib
    model(PASS)
    monkeypatch.setattr(get_settings(), "kb_prereview_auto_publish", False)   # 开关关着也走第二级
    monkeypatch.setattr(get_settings(), "kb_candidate_shadow", False)
    monkeypatch.setattr(agent_review, "sample_rate", lambda db: 1.0)          # 与 OBJ 同一抽检口径
    with SessionLocal() as db:
        v = _pit(db, author, law, source_detail=OFFICIAL)
        assert agent_review.eligible(v) and not agent_review.prereview(v) and not agent_review.advisory(v)
        assert prereview.bucket(v, auto_publish=True) == "agent_auto"
        out = agent_review.run(db, v)
        assert out.status == "published" and out.sampled
        assert v.auto_review == "agent" and v.sample_state == "pending"
        assert not any(x.review_role == "content" for x in v.reviews)       # 不占专家工时
        v.item.retired = True
        db.commit()


def test_poisoned_or_frozen_pit_stays_human(lib, model, monkeypatch):
    (author, *_), law = lib
    model(PASS)
    monkeypatch.setattr(get_settings(), "kb_prereview_auto_publish", False)
    with SessionLocal() as db:
        v = _pit(db, author, law, source_detail=OFFICIAL)
        v.poison_flags = ["injection"]
        assert not agent_review.eligible(v) and not agent_review.prereview(v)
        assert prereview.bucket(v, auto_publish=True) == "human_required"
        v.poison_flags = None
        v.item.frozen_by = 1
        assert not agent_review.eligible(v) and not agent_review.prereview(v)
        assert prereview.bucket(v, auto_publish=True) == "human_required"
        v.item.frozen_by = None
        v.item.retired = True
        db.commit()


def test_practice_pit_stays_human(lib, model, monkeypatch):
    (author, *_), law = lib
    monkeypatch.setattr(get_settings(), "kb_prereview_auto_publish", True)
    assert meta.derive_kind("PIT", "internal") == "practice" and "practice" in meta.EXPERT_ONLY_KINDS
    assert set(meta.EXPERT_ONLY_KINDS) == {"practice", "golden"}
    with SessionLocal() as db:
        v = _pit(db, author, law, level3=True)                               # 专家萃取来源：第三级，专家拍板
        assert not agent_review.eligible(v) and not agent_review.prereview(v)
        assert agent_review.advisory(v)                                      # 只出意见，不自动发布
        v.item.knowledge_kind = "practice"
        assert not agent_review.eligible(v)
        assert prereview.bucket(v, auto_publish=True) == "human_required"
        v.item.retired = True
        db.commit()
