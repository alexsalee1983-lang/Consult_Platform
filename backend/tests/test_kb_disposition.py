"""#2186：知识在审逐条定去向（五种去向、无去向 == 0）与官方来源白名单单一来源。"""
import secrets

import pytest

from app.core.db import SessionLocal
from app.kb import disposition as dp
from app.kb import source_fill, sources
from app.models import KbItem, KbReview, KbVersion


def _v(doc_type: str = "SRC", ref: str = "虚拟办法", body: str = "第一条 虚拟条款", **kw) -> KbVersion:
    item = KbItem(doc_id=f"L1-TST-DSP-{secrets.token_hex(3)}", layer="L1", domain="TST", product="SOC",
                  doc_type=doc_type, stage="通用", import_key=f"dsp-{secrets.token_hex(3)}", retired=kw.pop("retired", False))
    v = KbVersion(version=1, status="in_review", title="虚拟办法 第一条", body=body, source_type="public",
                  ref_document=ref, candidate_result=kw.pop("candidate_result", ""), **kw)
    v.item = item
    return v


def _sf(**sf) -> dict:
    return {"source_fill": sf}


@pytest.mark.parametrize(("v", "rows", "who", "kind"), [
    (_v(), [], [], dp.AGENT),                                                   # SRC 没补全过 → Agent 补全
    (_v(), [_sf(stuck=[], filled=["code"])], [source_fill.REVIEWER], dp.AUTO),  # 核验已全过 → 自动发布
    (_v(), [_sf(stuck=["no_file"])], [source_fill.REVIEWER], dp.REFETCH),       # 原件找不到 → 重采（拍板 3）
    (_v(), [_sf(stuck=["code"], code_check={}, code_rule=source_fill.CODE_RULE, done=["查了正文开头"])],
     [source_fill.REVIEWER], dp.MANUAL),                                          # 现行口径文号仍卡 → 人工卡
    (_v(), [_sf(stuck=["code"])], [source_fill.REVIEWER], dp.AGENT),           # 旧口径文号卡点 → 按 B87 重排
    (_v(), [_sf(stuck=["confidential"])], [source_fill.REVIEWER], dp.AGENT),   # 现行 guard 未命中 → 放回补全
    (_v(), [_sf(stuck=["agent"], done=["模型调用失败"], attempt=1)], [source_fill.REVIEWER], dp.AGENT),
    (_v(), [_sf(stuck=["agent"], done=["模型调用失败"], attempt=9)], [source_fill.REVIEWER], dp.MANUAL),
    (_v(candidate_result="returned"), [], [], dp.MANUAL),                       # passed 但 auto_ok 为假 → 人工卡
    (_v(), [_sf(stuck=[])], ["expert1"], dp.MANUAL),                            # 人工动过 → 人工卡
    (_v(retired=True), [], [], dp.MANUAL),
    (_v(doc_type="SOP", ref=""), [], [], dp.MANUAL),                            # 非 SRC 依据为空（#2055）→ 人工卡
    (_v(body="管理员口令 password=Abcdef123456!"), [], [], dp.REJECT),         # 机密级仍命中 → 驳回（拍板 2）
])
def test_classify_each_kind(v, rows, who, kind):
    d = dp.classify(v, rows, who)
    assert d.kind == kind and d.kind in dp.KINDS and d.why


def test_manual_card_says_what_agent_did_and_where_stuck():
    d = dp.classify(_v(), [_sf(stuck=["timely"], done=["补了施行日期"])], [source_fill.REVIEWER])
    assert d.kind == dp.MANUAL and "补了施行日期" in d.why and source_fill.STUCK["timely"] in d.why


def test_invariant_every_in_review_version_has_one_disposition():
    with SessionLocal() as db:
        made = []
        for args, f in [(("SRC",), None), (("SRC",), _sf(stuck=["no_file"])), (("SOP", ""), None),
                        (("SRC",), _sf(stuck=["code"], code_check={}, code_rule=source_fill.CODE_RULE))]:
            v = _v(*args)
            db.add(v.item)
            db.flush()
            v.item_id = v.item.id
            db.add(v)
            db.flush()
            if f is not None:
                db.add(KbReview(version_id=v.id, reviewer=source_fill.REVIEWER, review_role=source_fill.ROLE,
                                decision="flag", comment="虚拟", findings=f))
            made.append(v.id)
        db.commit()
        got = dp.disposition_all(db)
        s = dp.summary(db)
        assert set(made) <= set(got)
        assert s["none"] == 0 and sum(s["by_kind"].values()) == s["total"] == len(got)
        assert {got[i].kind for i in made} == {dp.AGENT, dp.REFETCH, dp.MANUAL}


def test_official_source_reads_registry_whitelist_only(monkeypatch):
    """拍板 1：平台官方来源口径 == 来源登记表正式来源（采集机派发白名单），不再有硬编码域名。"""
    assert not hasattr(sources, "OFFICIAL_HOSTS")
    monkeypatch.setattr(sources, "_registry_whitelist", lambda: ("https://www.tc260.org.cn/",))
    assert sources.is_official("https://www.tc260.org.cn/front/x.pdf")
    assert sources.is_official("https://sub.www.tc260.org.cn/a")
    assert not sources.is_official("https://www.gov.cn/zhengce/1.htm")          # 未登记即不认
    assert not sources.is_official("https://www.tc260.org.cn.evil.example/")
    with sources.official_whitelist(("https://www.gov.cn/",)):
        assert sources.is_official("https://www.gov.cn/zhengce/1.htm")
        assert not sources.is_official("https://www.tc260.org.cn/front/x.pdf")


def test_official_source_follows_active_registry_rows(monkeypatch):
    from app.kb import gap_pool
    from app.models import KbSource

    monkeypatch.setattr(sources, "_registry_whitelist", lambda: gap_pool.whitelist(SessionLocal()))
    host = f"dsp-{secrets.token_hex(3)}.example.gov.cn"
    with SessionLocal() as db:
        s = KbSource(code=f"SR-{secrets.token_hex(3)}", name="虚拟来源", url=f"https://{host}/", host=host,
                     license="公开", authority_kind="法律", authority_level=1, status="candidate", created_by="t")
        db.add(s)
        db.commit()
        assert not sources.is_official(f"https://{host}/a.pdf")
        s.status = "active"
        db.commit()
        assert sources.is_official(f"https://{host}/a.pdf")
        db.delete(s)
        db.commit()
