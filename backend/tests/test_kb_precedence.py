"""六期 B69：统一选优次序（只用虚拟数据）。"""
from datetime import date
from types import SimpleNamespace

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import agent_review, authority, conflict_rules, precedence

from . import test_kb_agent_review as ar
from .test_kb_agent_review import BODY, PASS, _submitted
from .test_kb_intake_b43 import _intake

lib, model = ar.lib, ar.model
TODAY = date(2030, 6, 1)


def _v(doc="", code="", source_type="internal", layer="L3", eff=None, status="published", retired=False, ver=""):
    item = SimpleNamespace(layer=layer, retired=retired, industries=[])
    return SimpleNamespace(ref_document=doc, ref_code=code, source_type=source_type, item=item, effective_date=eff,
                           status=status, candidate_result="", ref_version=ver)


def test_authority_order_s1_to_s4():
    law, std = _v("示范数据安全法"), _v("示范标准", "GB/T 99999-2029")
    ref, practice = _v("示范行业白皮书", source_type="public"), _v()
    assert [precedence.authority_rank(x) for x in (1, 2, 3, None, 4)] == [0, 1, 2, 3, 4]
    ranked = sorted([practice, ref, std, law], key=lambda x: precedence.key(x, today=TODAY))
    assert ranked == [law, std, ref, practice]
    assert precedence.reason(law, practice, today=TODAY) == "权威 S1 高于 公司实践"
    assert precedence.reason(practice, law, today=TODAY) == ""


def test_same_authority_current_beats_upcoming_and_replaced():
    cur = _v("示范数据安全法", eff=date(2029, 1, 1))
    soon = _v("示范数据安全法", eff=date(2031, 1, 1))
    old = _v("示范数据安全法", status="superseded")
    assert sorted([old, soon, cur], key=lambda x: precedence.key(x, today=TODAY)) == [cur, soon, old]
    assert precedence.reason(cur, soon, today=TODAY) == "现行优于即将实施"
    # 再同级看项目数、信息完整度
    full = _v("示范数据安全法", ver="2029")
    assert precedence.better(full, _v("示范数据安全法"), today=TODAY)
    assert precedence.reason(full, _v("示范数据安全法"), today=TODAY) == "信息更完整"
    assert precedence.key(_v(), projects=5, today=TODAY) < precedence.key(_v(), projects=1, today=TODAY)


def test_search_tiebreak_uses_same_order():
    # 检索同分排序与选优次序一致：公司实践（不分级）排在 S3 后、S4 前
    assert sorted([4, None, 3, 1, 2], key=authority.sort_rank) == [1, 2, 3, None, 4]


def test_merge_into_lower_authority_goes_to_human(lib, model, monkeypatch):
    """收录判定“合并为印证”，但本条按选优次序优于对方（S1 依据 vs S3 参考资料）：不直接退回，转人工定主条目。"""
    (author, _, _), law = lib
    monkeypatch.setattr(get_settings(), "kb_intake_verdict_live", True)
    with SessionLocal() as db:
        author = db.merge(author)
        old = _submitted(db, author, "示范行业白皮书", BODY + "\n白皮书要点。")
        old.status = "published"
        old.item.current_version_id = old.id
        db.commit()
        model({**PASS, **_intake("合并为印证", novel=False), "merge_with": old.item.doc_id})
        v = _submitted(db, author, law, BODY, ref_code="主席令第9号")      # 文号 → S1
        out = agent_review.run(db, v)
        assert v.status != "rejected" and out.status != "rejected"
        pr = next(r for r in v.reviews if r.review_role == "agent").findings["precedence"]
        assert pr["primary"] == v.item.doc_id and pr["over"] == old.item.doc_id and "S1" in pr["reason"]


def test_conflict_block_carries_order_and_tier():
    o = _v("示范数据安全法")
    o.title, o.summary, o.body = "示范条目", "摘要", ""
    pre = conflict_rules.Prejudge(relations=[conflict_rules.Relation("KB-1", "agent", "示范条目", o)])
    block = conflict_rules.agent_block(pre)
    assert block.startswith("选优次序：权威（S1 > S2 > S3 > 公司实践 > S4）") and "权威：S1" in block
