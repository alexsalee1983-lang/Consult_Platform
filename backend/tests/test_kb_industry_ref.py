"""六期 B68：行业参考层 + S4 来源（知识区 k0029）。等级四级、S4 审批、未批准来源拒收、摘录上限、发布门槛、迁移升降。"""
import uuid

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text

from app.core.db import SessionLocal
from app.core.migrate import alembic_config, upgrade_to_head
from app.core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT
from app.kb import authority, industry_ref, source_registry
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent, create_draft, create_item
from app.kb.meta import MetaError
from app.models import KbItem, User

from .conftest import create_user

LICENSE = "公开白皮书，版权归发布方所有，内部引用须注明出处"
BODY = "## 要点\n\n- 运营指标按季度复盘\n\n> 厂商白皮书原文的一句短摘录。\n"


def _user(name: str) -> User:
    with SessionLocal() as db:
        return db.query(User).filter_by(username=name).one()


@pytest.fixture(scope="module")
def people():
    return {"expert": create_user((KNOWLEDGE_EXPERT,))[0], "admin": create_user((KNOWLEDGE_ADMIN,))[0],
            "admin2": create_user((KNOWLEDGE_ADMIN,))[0]}


def _source(people, *, approve: bool, kind: str = "厂商资料") -> str:
    with SessionLocal() as db:
        src = source_registry.create(db, _user(people["admin"]), name="测试友商白皮书", authority_kind=kind,
                                     url=f"https://vendor.example.com/ref-{uuid.uuid4().hex[:8]}", license=LICENSE)
        if approve:
            source_registry.transition(db, _user(people["admin"]), src.code, "trial")
            source_registry.transition(db, _user(people["admin2"]), src.code, "active")
        return src.code


def _item(code: str, body: str = BODY, score: int | None = None):
    m = ItemMeta(layer="L3", domain="OPS", product="SOC", doc_type="REF", stage="设计", capabilities=["运营"],
                 source_code=code)
    c = VersionContent(title="友商运营指标做法要点", body=body, source_type="public", source_detail="友商白皮书",
                       marketing_score=score)
    with SessionLocal() as db:
        v = create_item(db, m, c, created_by="tester")
        return v.id, v.item.knowledge_kind


def test_levels_four_tiers_constants_in_one_place():
    assert source_registry.AUTHORITY_LEVELS is authority.KIND_LEVELS
    assert authority.KIND_LEVELS["厂商资料"] == authority.KIND_LEVELS["咨询公司资料"] == authority.INDUSTRY_LEVEL == 4
    assert authority.KIND_LEVELS["权威机构指南"] == 3 and authority.S_CODES[4] == "S4"
    assert authority.INDUSTRY_LEVEL not in authority.BASIS_LEVELS
    assert authority.label(4) == "行业参考（非依据）"
    # 检索同分：行业参考排在三层（含不分级的内部条目）之后
    assert authority.sort_rank(4) > authority.sort_rank(None) > authority.sort_rank(3)
    assert authority.infer_level(ref_document="某法", knowledge_kind="industry") == 4


def test_s4_source_needs_copyright_and_manual_approval(people):
    with SessionLocal() as db, pytest.raises(source_registry.SourceError) as e:
        source_registry.create(db, _user(people["admin"]), name="x", url="https://vendor.example.com/nolic",
                               license="可内部引用", authority_kind="厂商资料")
    assert "版权" in e.value.detail
    code = _source(people, approve=False)
    with SessionLocal() as db:
        source_registry.transition(db, _user(people["admin"]), code, "trial")
        assert source_registry.get(db, code).status == "trial"          # S4 不自动转正式
        with pytest.raises(source_registry.SourceError):               # 登记人本人不能批
            source_registry.transition(db, _user(people["admin"]), code, "active")
        with pytest.raises(source_registry.SourceError):               # 知识专家不能批
            source_registry.transition(db, _user(people["expert"]), code, "active")
        assert source_registry.transition(db, _user(people["admin2"]), code, "active").authority_level == 4


def test_unapproved_s4_source_rejected(people):
    code = _source(people, approve=False)
    with pytest.raises(MetaError, match="未经知识管理员批准"):
        _item(code)
    with pytest.raises(MetaError, match="未登记"):
        m = ItemMeta(layer="L3", domain="OPS", product="SOC", doc_type="REF", stage="设计", capabilities=["运营"],
                     knowledge_kind="industry", source_code="SR-9999")
        with SessionLocal() as db:
            create_item(db, m, VersionContent(title="t", body=BODY, source_type="public", source_detail="x"), "tester")
    s3 = _source(people, approve=True, kind="权威机构指南")
    with pytest.raises(MetaError, match="只有行业参考条目挂来源编号"):
        _item(s3)


def test_excerpt_over_limit_rejected(people):
    code = _source(people, approve=True)
    assert industry_ref.excerpts("> 甲\n> 乙\n\n正文「丙」“丁”") == ["甲乙", "丙", "丁"]
    with pytest.raises(MetaError, match="摘录超过 200 字"):
        _item(code, body="要点\n\n> " + "字" * 201)
    with pytest.raises(MetaError, match="摘录超过 200 字"):
        _item(code, body="要点「" + "字" * 201 + "」")
    vid, kind = _item(code, body="要点\n\n> " + "字" * 200)
    assert kind == "industry"
    with SessionLocal() as db:
        item = db.get(KbItem, db.get(rv.KbVersion, vid).item_id)
        assert item.source_code == code
        with pytest.raises(MetaError, match="摘录超过"):              # 修订也拒收
            create_draft(db, item, VersionContent(title="t", body="> " + "字" * 300, source_type="public",
                                                  source_detail="x"), "tester")


def test_publish_gate_marketing_score_and_source(people):
    code = _source(people, approve=True)
    for score, ok in ((None, False), (41, False), (40, True)):
        vid, _ = _item(code, score=score)
        with SessionLocal() as db:
            v = db.get(rv.KbVersion, vid)
            if ok:
                rv.publish(db, v)
                assert v.status == "published"
            else:
                with pytest.raises(rv.ReviewError, match="行业参考未过入库门槛"):
                    rv.publish(db, v)
                assert v.status == "draft"
    vid, _ = _item(code, score=10)
    with SessionLocal() as db:                                         # 来源降级后不再发布
        source_registry.transition(db, _user(people["admin"]), code, "demoted", reason="营销属性高")
        with pytest.raises(rv.ReviewError, match="未经知识管理员批准"):
            rv.publish(db, db.get(rv.KbVersion, vid))
    with pytest.raises(MetaError, match="0～100"):
        _item(code, score=101)


def test_k0029_upgrade_downgrade(tmp_path):
    main = create_engine(f"sqlite:///{tmp_path / 'main.db'}")
    kb = create_engine(f"sqlite:///{tmp_path / 'kb.db'}")
    upgrade_to_head(main, kb)
    with kb.begin() as conn:
        assert "source_code" in {c["name"] for c in inspect(conn).get_columns("kb_items")}
        assert "marketing_score" in {c["name"] for c in inspect(conn).get_columns("kb_versions")}
        conn.execute(text("INSERT INTO kb_sources (id, code, name, url, host, publisher, license, authority_kind, "
                          "authority_level, status, note, created_by, approved_by, created_at, updated_at) VALUES "
                          "(1, 'SR-0001', 'v', 'https://v.example.com/', 'v.example.com', '', '版权', '厂商资料', 4, "
                          "'active', '', 't', '', '2026-12-06', '2026-12-06')"))
        cfg = alembic_config(conn, "kb")
        command.downgrade(cfg, "k0028_kb_health_snapshots")
        assert "source_code" not in {c["name"] for c in inspect(conn).get_columns("kb_items")}
        assert "marketing_score" not in {c["name"] for c in inspect(conn).get_columns("kb_versions")}
        assert conn.execute(text("SELECT authority_level FROM kb_sources WHERE id = 1")).scalar() == 3
        command.upgrade(cfg, "head")
        assert conn.execute(text("SELECT authority_level FROM kb_sources WHERE id = 1")).scalar() == 4
        assert "source_code" in {c["name"] for c in inspect(conn).get_columns("kb_items")}
    main.dispose()
    kb.dispose()


def test_limits_from_rules_file(monkeypatch):
    """K3（#1228，X12-2）：摘录上限、营销占比上限取规则文件，改规则即生效（不再是代码常量）。"""
    from dataclasses import replace

    from app.kb import reconcile

    assert industry_ref.limits() == (200, 40)
    real = reconcile.load_rules()
    monkeypatch.setattr(reconcile, "load_rules", lambda base=None: replace(real, excerpt_max=5, marketing_max=10))
    with pytest.raises(MetaError, match="超过 5 字"):
        industry_ref.check_excerpts("> 一二三四五六")
    with SessionLocal() as db:
        monkeypatch.setattr(industry_ref, "source_problem", lambda db, code: "")
        assert industry_ref.publish_block(db, "S4-X", "要点", 11) == "营销识别分 11 高于阈值 10，不收"
        assert industry_ref.publish_block(db, "S4-X", "要点", 10) == ""
