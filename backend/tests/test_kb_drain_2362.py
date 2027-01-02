"""#2362：人工卡 retry_exhausted / no_source 与回扫 no_manifest 自动消化（12-29 拍板 2，自动化优先）。"""
import json
import secrets
import uuid
from datetime import timedelta

from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.kb import agent_review as ar
from app.kb import disposition as dp
from app.kb import source_fill, sources
from app.models import Job, KbGap, KbItem, KbReview, KbVersion


def _v(doc_type: str = "SRC", ref: str = "", **kw) -> KbVersion:
    item = KbItem(doc_id=f"L1-TST-DRN-{secrets.token_hex(3)}", layer="L1", domain="TST", product="SOC",
                  doc_type=doc_type, stage="通用", import_key=f"drn-{secrets.token_hex(3)}")
    v = KbVersion(version=1, status="in_review", title="虚拟办法 第一条", body="第一条 虚拟条款", source_type="public",
                  ref_document=ref or f"虚拟办法{secrets.token_hex(3)}", **kw)
    v.item = item
    return v


def _sf(**sf) -> dict:
    return {"source_fill": sf}


NOW = "2027-01-02T00:00:00+00:00"                     # #2343 修复之后记的卡点


def _ago(days: float) -> str:
    return (utcnow() - timedelta(days=days)).isoformat()


def _make(db, v: KbVersion, fill: dict | None = None) -> int:
    db.add(v.item)
    db.flush()
    v.item_id = v.item.id
    db.add(v)
    db.flush()
    if fill is not None:
        db.add(KbReview(version_id=v.id, reviewer=source_fill.REVIEWER, review_role=source_fill.ROLE,
                        decision="flag", comment="虚拟", findings=fill))
    db.commit()
    return v.id


# ---- 1. no_source：原件找不到又没有白名单原网址 → 直接驳回回流，不进人工卡 ----

def test_no_source_rejected_not_manual():
    for stuck in ("no_file", "missing"):
        d = dp.classify(_v(), [_sf(stuck=[stuck])], [source_fill.REVIEWER])
        assert d.kind == dp.REJECT and d.reason == dp.NO_SOURCE and "回流" in d.why


def test_old_no_manifest_skip_goes_back_to_rescan_new_one_rejected():
    old = _sf(stuck=["no_manifest"], skip=True)                                 # 口径升级前记的
    d = dp.classify(_v(), [old], [source_fill.REVIEWER])
    assert d.kind == dp.AGENT and d.reason == dp.REMATCH
    new = _sf(stuck=["no_manifest"], skip=True, match=source_fill.MATCH_V)       # 新口径比过仍对不上
    d = dp.classify(_v(), [new], [source_fill.REVIEWER])
    assert d.kind == dp.REJECT and d.reason == dp.NO_SOURCE


def test_execute_rejects_no_source_and_records_gap_by_document_name():
    ref = f"虚拟回流办法{uuid.uuid4().hex[:6]}"
    with SessionLocal() as db:
        vid = _make(db, _v(ref=ref), _sf(stuck=["missing"]))
        out = dp.execute(db, "platform")
        assert db.get(KbVersion, vid).status == "rejected"
        gap = db.scalar(select(KbGap).where(KbGap.gap_key == ref))
        assert gap is not None and f"reject-{vid}" in gap.events
        assert out["auto_drain_by"][dp.NO_SOURCE] >= 1 and out["manual_by_reason"]["no_source"] == 0


# ---- 2. retry_exhausted：可重试的放回一次，确定失败的驳回回流 ----

def test_fill_exhausted_retryable_put_back_once_then_waits_for_model():
    rows = [_sf(stuck=["agent"], done=["模型调用失败"], attempt=9, at=NOW)]
    d = dp.classify(_v(), rows, [source_fill.REVIEWER])
    assert d.kind == dp.AGENT and d.reason == dp.EXHAUSTED_RETRY
    st = {"kind": dp.AGENT, "since": _ago(0.1), dp.EXHAUSTED_RETRY: 1, "retry_at": _ago(0.1)}
    assert dp.classify(_v(), rows, [source_fill.REVIEWER], st).reason == dp.EXHAUSTED_WAIT
    st = {**st, "retry_at": _ago(1)}
    d = dp.classify(_v(), rows, [source_fill.REVIEWER], st)
    assert d.kind == dp.AGENT and d.reason == dp.MODEL_WAIT              # #2630：模型不可用类不驳回，等恢复重排
    requeued = [_sf(stuck=["agent"], done=["模型调用失败"], attempt=9, requeue=True)]
    fresh = {**st, "retry_at": _ago(0.1)}
    assert dp.classify(_v(), requeued, [source_fill.REVIEWER], fresh).reason == dp.EXHAUSTED_WAIT


def test_src_requeued_not_rescanned_after_retry_hours():
    """#2374：SRC 放回后积压回扫一直不重扫，过 RETRY_HOURS 出结论；#2630：模型不可用类改等模型恢复重排，不驳回。"""
    requeued = [_sf(stuck=["agent"], done=["模型调用失败"], attempt=9, requeue=True, at=NOW)]
    st = {"kind": dp.AGENT, "since": _ago(1), dp.EXHAUSTED_RETRY: 1, "retry_at": _ago(1)}
    d = dp.classify(_v(), requeued, [source_fill.REVIEWER], st)
    assert d.kind == dp.AGENT and d.reason == dp.MODEL_WAIT
    no_mark = {"kind": dp.AGENT, "since": _ago(1)}             # #2152 机密级重检放回（无放回标记）照旧等回扫
    assert dp.classify(_v(), requeued, [source_fill.REVIEWER], no_mark).reason == dp.EXHAUSTED_WAIT
    paused = [_sf(stuck=["paused"], done=["自动发布已暂停（虚拟）"], attempt=9, requeue=True)]
    d = dp.classify(_v(), paused, [source_fill.REVIEWER], st)
    assert d.kind == dp.MANUAL and d.reason == "retry_exhausted"


def test_fill_exhausted_definite_failure_rejected_pre_2343_retried():
    after = [_sf(stuck=["agent"], done=["Agent 返回格式无法解析"], attempt=9, at=NOW)]
    d = dp.classify(_v(), after, [source_fill.REVIEWER])
    assert d.kind == dp.REJECT and d.reason == dp.RETRY_FAILED
    before = [_sf(stuck=["agent"], done=["Agent 返回格式无法解析"], attempt=9, at="2026-12-20T00:00:00")]
    assert dp.classify(_v(), before, [source_fill.REVIEWER]).reason == dp.EXHAUSTED_RETRY
    legacy = [_sf(stuck=["agent"], done=["Agent 返回格式无法解析"], attempt=9)]       # 没记时间：#2343 之前
    assert dp.classify(_v(), legacy, [source_fill.REVIEWER]).reason == dp.EXHAUSTED_RETRY


def test_paused_only_exhausted_never_rejected():
    rows = [_sf(stuck=["paused"], done=["自动发布已暂停（虚拟）"], attempt=9)]
    st = {"kind": dp.AGENT, "since": _ago(1), dp.EXHAUSTED_RETRY: 1, "retry_at": _ago(1)}
    d = dp.classify(_v(), rows, [source_fill.REVIEWER], st)
    assert d.kind == dp.MANUAL and d.reason == "retry_exhausted"


def test_agent_review_exhausted_retry_then_reject(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    v, who = _v(doc_type="REF", ref="虚拟依据"), [ar.REVIEWER]
    st = {"kind": dp.MANUAL, "since": _ago(0.5), "agent_retry": dp.AGENT_RETRY}
    failed = [{"agent": "failed", "note": "模型调用失败", "at": NOW}]
    assert dp.classify(v, [], who, st, agent_rows=failed).reason == dp.EXHAUSTED_RETRY
    bad = [{"agent": "failed", "note": "Agent 返回格式无法解析", "at": NOW}]
    assert dp.classify(v, [], who, st, agent_rows=bad).reason == dp.RETRY_FAILED
    st2 = {**st, "kind": dp.AGENT, dp.EXHAUSTED_RETRY: 1, "retry_at": _ago(1)}
    d = dp.classify(v, [], who, st2, agent_rows=failed)
    assert d.kind == dp.AGENT and d.reason == dp.MODEL_WAIT                # #2630
    d = dp.classify(v, [], who, st2, agent_rows=bad)
    assert d.kind == dp.REJECT and d.reason == dp.RETRY_FAILED


def test_execute_puts_src_exhausted_back_once(monkeypatch):
    called = []
    monkeypatch.setattr(source_fill, "enqueue_daily", lambda db: called.append(1) or 1)
    with SessionLocal() as db:
        vid = _make(db, _v(), _sf(stuck=["agent"], done=["模型调用失败"], attempt=9))
        dp.execute(db, "platform")
        st = dp.state(db, vid)
        assert st[dp.EXHAUSTED_RETRY] == 1 and st.get("retry_at") and called
        f = db.scalar(select(KbReview.findings).where(KbReview.version_id == vid, KbReview.review_role == source_fill.ROLE))
        assert f["source_fill"]["requeue"] is True
        assert vid not in source_fill._done_ids(db, False)                      # 回扫照扫
        dp.execute(db, "platform")                                              # 等回扫期间不驳回
        assert db.get(KbVersion, vid).status == "in_review"


def test_execute_retries_non_src_exhausted_once(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    with SessionLocal() as db:
        vid = _make(db, _v(doc_type="REF", ref="虚拟依据"))
        db.add(KbReview(version_id=vid, reviewer=ar.REVIEWER, review_role=ar.ROLE, decision="flag", comment="虚拟",
                        findings={"agent": "failed", "note": "模型调用失败"}))
        db.add(KbReview(version_id=vid, reviewer=dp.REVIEWER, review_role=dp.ROLE, decision="flag", comment="虚拟",
                        findings={"disposition": {"kind": dp.MANUAL, "since": _ago(0.5),
                                                  "agent_retry": dp.AGENT_RETRY}}))
        db.commit()
        dp.execute(db, "platform")
        dp.execute(db, "platform")
        jobs_ = [j for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review"))
                 if json.loads(j.payload or "{}").get("version_id") == vid]
        assert len(jobs_) == 1 and dp.state(db, vid)[dp.EXHAUSTED_RETRY] == 1


# ---- 3. 回扫换口径对清单：规范化名称、网址去参数、标准号、sha256（一对一才用） ----

HEAD = "文件名,名称,文号/标准号,现行状态,原网址,获取方式,sha256\n"


def test_normalizers():
    assert source_fill.norm_title("《虚拟 管理办法》.pdf") == source_fill.norm_title("虚拟管理办法")
    assert source_fill.norm_title("ＡＢＣ（试行）") == source_fill.norm_title("abc(试行)")
    assert (source_fill.norm_url("https://www.x.gov.cn/a/b.html?id=1#t")
            == source_fill.norm_url("http://X.gov.cn/a/b.html/"))
    assert source_fill.norm_code("GB/T 22239—2019") == source_fill.norm_code("GBT22239-2019")


def _lib(db, ref: str, **kw) -> int:
    return _make(db, _v(ref=ref, **kw))


def test_rematch_by_normalized_title_url_code_and_sha(tmp_path):
    tag = uuid.uuid4().hex[:6]
    a, b, c, d, e = (f"虚拟{x}办法{tag}" for x in "甲乙丙丁戊")
    root = tmp_path / "dl"
    root.mkdir()
    rows = [f"a.txt,《{a}》,,现行,https://x{tag}.gov.cn/a,,",
            f"b.txt,{b}（修订稿）,,现行,https://www.y{tag}.gov.cn/b?from=list,,",
            f"c.txt,{c}改名,GB/T 9{tag[:3]}-2020,现行,,,",
            f"d.txt,{d}改名,,现行,,,{'d' * 64}",
            f"e1.txt,{e}版一,,现行,https://z{tag}.gov.cn/e,,", f"e2.txt,{e}版二,,现行,https://z{tag}.gov.cn/e,,"]
    (root / "m.csv").write_text(HEAD + "\n".join(rows) + "\n", encoding="utf-8")
    for f in "abcde":
        (root / f"{f}.txt").write_text("第一条 虚拟", encoding="utf-8")
    with SessionLocal() as db:
        _lib(db, a)
        _lib(db, b, source_detail=f"公开资料：https://y{tag}.gov.cn/b")
        _lib(db, c, ref_code=f"GB/T9{tag[:3]}—2020")
        _lib(db, d)
        done = _lib(db, d)                                                      # 同一原件另一条款补过、记了 sha256
        db.add(KbReview(version_id=done, reviewer="platform:other", review_role=source_fill.ROLE,
                        decision="pass", comment="虚拟", findings=_sf(sha256="d" * 64, stuck=[])))
        _lib(db, e, source_detail=f"公开资料：https://z{tag}.gov.cn/e")
        db.commit()
        groups: dict[str, list[KbVersion]] = {}
        for v in db.scalars(select(KbVersion).where(KbVersion.ref_document.in_([a, b, c, d, e]))):
            if v.id != done:
                groups.setdefault(v.ref_document, []).append(v)
        by_title, _ = source_fill._manifests(root)
        got = source_fill._rematch(groups, by_title, source_fill._fill_shas(db))
        assert {t for t in got} == {a, b, c, d}                                 # 戊：清单里一个网址两个名称，不猜
        assert got[c][0][0].code.startswith("GB/T 9")


def test_write_skips_marks_match_version():
    with SessionLocal() as db:
        vid = _lib(db, f"虚拟找不到{uuid.uuid4().hex[:6]}")
        assert source_fill.write_skips(db, {vid: "no_manifest"}) == 1
        db.commit()
        f = db.scalar(select(KbReview.findings).where(KbReview.version_id == vid, KbReview.review_role == source_fill.ROLE))
        assert f["source_fill"]["match"] == source_fill.MATCH_V
        with sources.official_whitelist(()):
            assert dp.classify(db.get(KbVersion, vid), [f], [source_fill.REVIEWER]).kind == dp.REJECT
