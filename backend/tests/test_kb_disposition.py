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
    (_v(), [_sf(stuck=["no_file"])], [source_fill.REVIEWER], dp.REJECT),        # #2362 原件找不到、无白名单原网址 → 驳回回流
    (_v(), [_sf(stuck=["code"], code_check={}, code_rule=source_fill.CODE_RULE, done=["查了正文开头"])],
     [source_fill.REVIEWER], dp.REJECT),                                          # #2270 现行口径文号仍卡、无原网址 → 驳回
    (_v(), [_sf(stuck=["code"])], [source_fill.REVIEWER], dp.AGENT),           # 旧口径文号卡点 → 按 B87 重排
    (_v(), [_sf(stuck=["confidential"])], [source_fill.REVIEWER], dp.AGENT),   # 现行 guard 未命中 → 放回补全
    (_v(), [_sf(stuck=["agent"], done=["模型调用失败"], attempt=1)], [source_fill.REVIEWER], dp.AGENT),
    (_v(), [_sf(stuck=["agent"], done=["模型调用失败"], attempt=9)], [source_fill.REVIEWER], dp.AGENT),   # #2362 放回一次
    (_v(candidate_result="returned"), [], [], dp.REJECT),                       # #2353 Agent 抽检退回 → 直接驳回
    (_v(candidate_result="returned"), [], ["expert1"], dp.MANUAL),              # 人工抽检退回 → 人工卡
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
                        (("SRC",), _sf(stuck=["confidential"], guard={"secret": 1})),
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
        assert {got[i].kind for i in made} == {dp.AGENT, dp.REJECT, dp.MANUAL}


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


# ---- P1：去向执行接到每小时任务（disposition.execute） ----

from datetime import timedelta  # noqa: E402

from sqlalchemy import select  # noqa: E402

from app.core.db import utcnow  # noqa: E402
from app.models import Job, KbGap  # noqa: E402


def _ago(days: float) -> str:
    return (utcnow() - timedelta(days=days)).isoformat()


def test_confidential_with_recorded_guard_hits_is_rejected():
    """拍板 2：补全时原件经机密级检测命中、已记类别的（重检仍命中）直接驳回，不留在审。"""
    d = dp.classify(_v(), [_sf(stuck=["confidential"], guard={"secret": 1})], [source_fill.REVIEWER])
    assert d.kind == dp.REJECT


def test_aged_agent_fill_goes_to_refetch_then_rejected_after_second_failure():
    url = "https://www.tc260.org.cn/front/x.pdf"
    v = _v(source_detail=f"原网址 {url}")
    with sources.official_whitelist(("https://www.tc260.org.cn/",)):
        assert dp.classify(v, [], [], {"kind": dp.AGENT, "since": _ago(0.5)}).kind == dp.AGENT
        assert dp.classify(v, [], [], {"kind": dp.AGENT, "since": _ago(3)}).kind == dp.REFETCH
        st = {"kind": dp.REFETCH, "since": _ago(1), "refetch_at": _ago(1)}
        assert dp.classify(v, [_sf(stuck=["no_file"])], [], st).kind == dp.REFETCH
        st = {"kind": dp.REFETCH, "since": _ago(9), "refetch_at": _ago(9)}
        got = dp.classify(v, [_sf(stuck=["no_file"])], [], st)
        assert got.kind == dp.REJECT and "重采" in got.why                         # 拍板 3：再失败下线
    # 没有白名单内原网址的无法重采 → 驳回回流（#2362）
    assert dp.classify(_v(), [_sf(stuck=["no_file"])], [], None).kind == dp.REJECT
    assert dp.classify(_v(), [], [], {"kind": dp.AGENT, "since": _ago(3)}).kind == dp.MANUAL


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


def test_execute_acts_once_per_transition_and_keeps_invariant(monkeypatch):
    host = f"dsp-{secrets.token_hex(3)}.example.gov.cn"
    url = f"https://{host}/a.pdf"
    monkeypatch.setattr(sources, "_registry_whitelist", lambda: (f"https://{host}/",))
    monkeypatch.setattr(dp, "_whitelist", lambda db: (f"https://{host}/",))
    with SessionLocal() as db:
        rej = _make(db, _v(body="管理员口令 password=Abcdef123456!"))
        ref = _make(db, _v(source_detail=f"原网址 {url}"), _sf(stuck=["no_file"]))
        man = _make(db, _v(doc_type="SOP", ref=""))
        out = dp.execute(db, "platform")
        assert out["none"] == 0 and sum(out["by_kind"].values()) == out["total"]
        assert db.get(KbVersion, rej).status == "rejected"
        gap = db.scalar(select(KbGap).where(KbGap.gap_key == url))
        assert gap is not None and gap.status == "open" and "external" in gap.kinds
        st = dp.state(db, ref)
        assert st["kind"] == dp.REFETCH and st.get("refetch_at")
        assert dp.state(db, man)["kind"] == dp.MANUAL and dp.state(db, man)["why"]
        n_events = len(gap.events)
        again = dp.execute(db, "platform")                                       # 第二轮：去向没变，不重复动作
        assert again["acted"].get(dp.REFETCH, 0) == 0
        db.refresh(gap)
        assert len(gap.events) == n_events
        # 重采超期仍找不到原件 → 驳回（下线）
        r = dp._state_row(db, ref)
        r.findings = {"disposition": {**st, "refetch_at": _ago(9), "since": _ago(9), "refetch_tick": _ago(0.04)}}
        db.commit()
        dp.execute(db, "platform")
        assert db.get(KbVersion, ref).status == "rejected"


def test_execute_enqueues_agent_review_once_for_non_src(monkeypatch):
    from app.kb import agent_review

    monkeypatch.setattr(agent_review, "eligible", lambda v: True)
    with SessionLocal() as db:
        vid = _make(db, _v(doc_type="SOP"))
        dp.execute(db, "platform")
        dp.execute(db, "platform")
        jobs_ = [j for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review"))
                 if f'"version_id": {vid}' in (j.payload or "") or f'"version_id":{vid}' in (j.payload or "")]
        assert len(jobs_) == 1


def test_execute_enqueues_src_backfill_only_on_transition(monkeypatch):
    """#2222：SRC 补全去向没变的后续每小时轮次不再调 enqueue_daily（回扫频率仍由 worker 每日决定）。"""
    calls = []
    monkeypatch.setattr(source_fill, "enqueue_daily", lambda db: calls.append(1) or 0)
    monkeypatch.setattr(source_fill, "progress", lambda db, h: {"published": 1})   # 有发布不算停滞（#2269 停滞另有触发）
    with SessionLocal() as db:
        _make(db, _v(), _sf(stuck=["code"]))
        dp.execute(db, "platform")
        assert len(calls) == 1
        dp.execute(db, "platform")
        dp.execute(db, "platform")
        assert len(calls) == 1


def test_worker_hourly_runs_disposition():
    from app import worker

    assert hasattr(worker, "_kb_disposition")


# ---- #2242：人工卡按原因分类，可由 Agent 按清单判的改回 Agent 先判 ----

from app.kb import agent_review as ar  # noqa: E402

_OK_CHECKS = {k: {"pass": True, "reason": "虚拟"} for k in ar.CHECKS}


def _agent_f(**kw) -> dict:
    return {"agent": "ok", "conclusion": "通过", "checks": _OK_CHECKS, "issues": [], "rules_failed": [],
            "verdict": {"verdict": "include"}, **kw}


@pytest.mark.parametrize(("v", "rows", "who", "reason"), [
    (_v(), [_sf(stuck=["timely"], done=["补了施行日期"])], [source_fill.REVIEWER], "fill_stuck"),
    (_v(candidate_result="returned"), [], ["expert1"], "human"),
    (_v(), [_sf(stuck=["boundary"])], [source_fill.REVIEWER], dp.BOUNDARY),
    (_v(), [_sf(stuck=[])], ["expert1"], "human"),
    (_v(retired=True), [], [], "human"),
    (_v(doc_type="SOP", ref=""), [], [], "no_ref"),
    (_v(doc_type="SOP"), [], [], "not_applicable"),
])
def test_every_manual_card_has_a_reason_category(v, rows, who, reason):
    d = dp.classify(v, rows, who)
    assert d.kind == dp.MANUAL and d.reason == reason and reason in dp.MANUAL_REASONS


def test_eligible_non_src_with_empty_ref_goes_to_agent_first(monkeypatch):
    """依据为空的第二级条目先交知识审核 Agent（Agent 审核里先补依据，#2055），不直接扔人工。"""
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    d = dp.classify(_v(doc_type="REF", ref=""), [], [])
    assert d.kind == dp.AGENT


def test_agent_failed_record_is_retried_then_exhausted(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    v, who = _v(doc_type="REF"), [ar.REVIEWER]
    failed = [_agent_f(agent="failed", conclusion="")]
    d = dp.classify(v, [], who, agent_rows=failed)
    assert d.kind == dp.AGENT and d.reason == "agent_retry"
    d = dp.classify(v, [], who, {"kind": dp.AGENT, "since": _ago(0.5), "agent_retry": dp.AGENT_RETRY},
                    agent_rows=failed)
    assert d.kind == dp.AGENT and d.reason == dp.EXHAUSTED_RETRY               # #2362：重排满放回一次


def test_agent_passed_but_paused_is_retried_once_resumed(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    v, who, rows = _v(doc_type="REF"), [ar.REVIEWER], [_agent_f()]
    assert dp.classify(v, [], who, agent_rows=rows, paused="抽检不通过率超限").reason == "paused"
    d = dp.classify(v, [], who, agent_rows=rows)
    assert d.kind == dp.AGENT and d.reason == "agent_retry"


def test_paused_resume_retry_not_counted_nor_exhausted(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    v, who, rows = _v(doc_type="REF"), [ar.REVIEWER], [_agent_f()]
    d = dp.classify(v, [], who, {"kind": dp.AGENT, "since": _ago(0.5), "agent_retry": dp.AGENT_RETRY}, agent_rows=rows)
    assert d.kind == dp.AGENT and d.reason == "agent_retry" and d.free


def test_agent_flagged_and_expert_cards_stay_manual(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    flagged = [_agent_f(conclusion="存疑", issues=[{"severity": "重要"}],          # #2504：只有两家冲突裁决留人工
                        dual={"conflict": True, "second": {"status": "ok"}})]
    d = dp.classify(_v(doc_type="REF"), [], [ar.REVIEWER], agent_rows=flagged)
    assert d.kind == dp.MANUAL and d.reason == "agent_flagged" and "1" in d.why
    monkeypatch.setattr(ar, "eligible", lambda v: False)
    monkeypatch.setattr(ar, "advisory", lambda v: True)
    d = dp.classify(_v(doc_type="CAS"), [], [ar.REVIEWER], agent_rows=[_agent_f()])
    assert d.kind == dp.MANUAL and d.reason == "expert" and "expert" in dp.HUMAN_REASONS


def test_retry_due_reads_agent_record():
    assert ar.retry_due(_agent_f(agent="failed")) == "failed"
    assert ar.retry_due(_agent_f()) == "paused"
    assert ar.retry_due(_agent_f(conclusion="存疑")) == ""
    assert ar.retry_due({}) == ""


def test_summary_and_audit_report_manual_by_reason(monkeypatch):
    """去向守恒：人工卡各原因之和 == 人工卡条数；看门狗（审计 kb.disposition）按新口径报原因计数。"""
    from app.models import AuditLog

    monkeypatch.setattr(ar, "eligible", lambda v: v.item.doc_type == "REF")
    with SessionLocal() as db:
        _make(db, _v(doc_type="SOP", ref=""))
        _make(db, _v(doc_type="SOP"))
        _make(db, _v(), _sf(stuck=["timely"], done=["补了施行日期"]))
        vid = _make(db, _v(doc_type="REF"))
        db.add(KbReview(version_id=vid, reviewer=ar.REVIEWER, review_role=ar.ROLE, decision="flag",
                        comment="虚拟", findings=_agent_f(agent="failed")))
        db.commit()
        s = dp.summary(db)
        assert s["none"] == 0 and sum(s["by_kind"].values()) == s["total"]
        mr = s["manual_by_reason"]
        assert set(mr) == set(dp.MANUAL_REASONS) and sum(mr.values()) == s["by_kind"][dp.MANUAL]
        assert s["human_required"] == sum(mr[k] for k in dp.HUMAN_REASONS)
        assert s["fill_stuck_by"].get("timely", 0) >= 1
        assert dp.disposition_all(db)[vid].reason == "agent_retry"
        out = dp.execute(db, "platform")
        assert sum(out["manual_by_reason"].values()) == out["by_kind"][dp.MANUAL]
        detail = db.scalar(select(AuditLog.detail).where(AuditLog.action == dp.ACTION).order_by(AuditLog.id.desc()))
        assert "manual_by_reason" in (detail or "")
        jobs_ = [j for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review"))
                 if f'"version_id": {vid}' in (j.payload or "")]
        assert len(jobs_) == 1 and '"retry": true' in jobs_[0].payload
        assert dp.state(db, vid)["agent_retry"] == 1
        dp.execute(db, "platform")                                  # 同一时段内不重复排
        assert len([j for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review"))
                    if f'"version_id": {vid}' in (j.payload or "")]) == 1


# ---- #2270 N3：文号永久卡点规则化 ----

_URL_DETAIL = "虚拟来源 https://www.tc260.org.cn/front/x.pdf"


def _code_sf(cc: str = "empty", **kw) -> dict:
    return _sf(stuck=["code"], code_check=cc, code_rule=source_fill.CODE_RULE, done=["已读原件正文"], **kw)


@pytest.fixture
def _wl(monkeypatch):
    monkeypatch.setattr(sources, "_registry_whitelist", lambda: ("https://www.tc260.org.cn/",))


def test_code_stuck_with_url_goes_refetch_not_manual(_wl):
    d = dp.classify(_v(source_detail=_URL_DETAIL), [_code_sf("not_in_text")], [source_fill.REVIEWER])
    assert d.kind == dp.REFETCH and d.reason == dp.CODE and d.sub == "code:not_in_text"
    assert source_fill.CODE_CHECKS["not_in_text"] in d.why


def test_code_stuck_without_url_rejected():
    d = dp.classify(_v(), [_code_sf("shape")], [source_fill.REVIEWER])
    assert d.kind == dp.REJECT and d.reason == dp.CODE


def test_code_stuck_refetched_then_rejected_after_window(_wl):
    from datetime import timedelta

    from app.core.db import utcnow

    now = utcnow()
    v, rows = _v(source_detail=_URL_DETAIL), [_code_sf()]
    st = {"kind": dp.REFETCH, "since": (now - timedelta(days=1)).isoformat(),
          "refetch_at": (now - timedelta(days=1)).isoformat()}
    assert dp.classify(v, rows, [source_fill.REVIEWER], st, now).kind == dp.REFETCH
    st["refetch_at"] = (now - timedelta(days=dp.REFETCH_DAYS + 1)).isoformat()
    d = dp.classify(v, rows, [source_fill.REVIEWER], st, now)
    assert d.kind == dp.REJECT and d.reason == dp.CODE


def test_code_stuck_with_boundary_stays_manual_and_old_rule_reruns():
    d = dp.classify(_v(), [_sf(stuck=["code", "boundary"], code_check="empty", code_rule=source_fill.CODE_RULE)],
                    [source_fill.REVIEWER])
    assert d.kind == dp.MANUAL and d.reason == dp.BOUNDARY and d.sub == "boundary+code"
    assert dp.classify(_v(), [_sf(stuck=["code"], code_check="empty")], [source_fill.REVIEWER]).kind == dp.AGENT


def test_summary_reports_code_distribution_and_no_code_in_manual():
    got = [dp.classify(_v(), [_code_sf(cc)], [source_fill.REVIEWER]) for cc in ("empty", "empty", "shape")]
    r = dp._reasons(got)
    assert r["fill_code_by"] == {"empty": 2, "shape": 1}
    assert not any("code" in k for k in r["fill_stuck_by"])
    assert r["manual_by_reason"]["fill_stuck"] == 0
# ---- #2269 N2：人工卡按原因设时限、到期有出口；停滞触发处理并接群告警 ----

def _man(days: float, **kw) -> dict:
    return {"kind": dp.MANUAL, "since": _ago(days), **kw}


def test_every_manual_reason_has_deadline_and_exit():
    assert set(dp.MANUAL_DAYS) == set(dp.MANUAL_REASONS) == set(dp.DEADLINE_EXIT)
    assert all(0 < n <= 7 for n in dp.MANUAL_DAYS.values())
    assert all(dp.DEADLINE_EXIT[k] == "escalate" for k in dp.HUMAN_REASONS)      # 须人担责的不由程序判


def test_manual_card_within_deadline_stays_manual():
    d = dp.classify(_v(), [_sf(stuck=["timely"], done=["补了施行日期"])], [source_fill.REVIEWER], _man(1))
    assert d.kind == dp.MANUAL and not d.overdue


def test_data_missing_manual_card_rejected_after_deadline():
    d = dp.classify(_v(), [_sf(stuck=["timely"])], [source_fill.REVIEWER], _man(dp.MANUAL_DAYS["fill_stuck"] + 1))
    assert d.kind == dp.REJECT and "时限" in d.why
    d = dp.classify(_v(doc_type="SOP", ref=""), [], [], _man(dp.MANUAL_DAYS["no_ref"] + 1))
    assert d.kind == dp.REJECT


def test_code_stuck_and_human_cards_escalate_not_rejected():
    rows = [_sf(stuck=["code", "boundary"], code_check={}, code_rule=source_fill.CODE_RULE)]
    d = dp.classify(_v(), rows, [source_fill.REVIEWER], _man(30))
    assert d.kind == dp.MANUAL and d.overdue                                # 文号+资质用语卡点（N3 后仍留人工）
    d = dp.classify(_v(candidate_result="returned"), [], ["expert1"], _man(30))
    assert d.kind == dp.MANUAL and d.reason == "human" and d.overdue


def test_agent_flagged_card_retried_once_then_rejected(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    flagged = [_agent_f(conclusion="存疑", issues=[{"severity": "重要"}],
                        dual={"conflict": True, "second": {"status": "ok"}})]
    v, who, days = _v(doc_type="REF"), [ar.REVIEWER], dp.MANUAL_DAYS["agent_flagged"] + 1
    d = dp.classify(v, [], who, _man(days), agent_rows=flagged)
    assert d.kind == dp.AGENT and d.reason == "deadline_retry"
    d = dp.classify(v, [], who, _man(days, deadline_retry=1), agent_rows=flagged)
    assert d.kind == dp.REJECT


def test_execute_deadline_retry_enqueues_agent_and_marks_state(monkeypatch):
    monkeypatch.setattr(ar, "eligible", lambda v: True)
    with SessionLocal() as db:
        vid = _make(db, _v(doc_type="REF"))
        db.add(KbReview(version_id=vid, reviewer=ar.REVIEWER, review_role=ar.ROLE, decision="flag", comment="虚拟",
                        findings=_agent_f(conclusion="存疑", issues=[{"severity": "重要"}],
                                          dual={"conflict": True, "second": {"status": "ok"}})))
        db.add(KbReview(version_id=vid, reviewer=dp.REVIEWER, review_role=dp.ROLE, decision="flag", comment="虚拟",
                        findings={"disposition": _man(9)}))
        db.commit()
        dp.execute(db, "platform")
        assert dp.state(db, vid).get("deadline_retry") == 1
        assert any(f'"version_id": {vid}' in (j.payload or "")
                   for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review")))


def test_stall_kicks_handling_once_per_episode(monkeypatch):
    calls: list[int] = []
    monkeypatch.setattr(source_fill, "enqueue_daily", lambda db: calls.append(1) or 1)
    monkeypatch.setattr(source_fill, "progress", lambda db, h: {"published": 0})
    with SessionLocal() as db:
        _make(db, _v(), _sf(stuck=["code"]))
        dp.execute(db, "platform")                                   # 去向变化：正常排一次回扫
        first = len(calls)
        out = dp.execute(db, "platform")                             # 条数不变、无动作、无发布 → 停滞，触发处理
        assert dp.AGENT in out["stalled"] and out["kicked"] >= 1 and len(calls) == first + 1
        again = dp.execute(db, "platform")                           # 同一段停滞不重复触发
        assert dp.AGENT in again["stalled"] and again["kicked"] == 0 and len(calls) == first + 1


def test_check_reports_stall_overdue_and_missed_rounds():
    from app.core import audit

    with SessionLocal() as db:
        audit.record(db, actor="platform", action=dp.ACTION, result="allowed", total=5, stalled=[dp.AGENT],
                     kicked=2, manual_overdue=3, human_required=4)
        lines = dp.check(db)
        assert any("停滞" in x and "Agent 补全" in x for x in lines) and any("3 条" in x for x in lines)
        assert not any("没跑一轮" in x for x in lines)
        assert any("没跑一轮" in x for x in dp.check(db, now=utcnow() + timedelta(hours=5)))
        audit.record(db, actor="platform", action=dp.ACTION, result="allowed", total=5, stalled=[], manual_overdue=0)
        assert dp.check(db) == []


def test_check_reports_owner_push_missing_2598():
    """#2598 N12：须人担责有条目但近 OWNER_HOURS 小时没有推负责人（kb.disposition_owner 审计为 0）即告警，推过就不报。"""
    from app.core import audit

    later = utcnow() + timedelta(hours=dp.OWNER_HOURS + 1)          # 窗口内没有任何测试写的推送审计
    with SessionLocal() as db:
        audit.record(db, actor="platform", action=dp.ACTION, result="allowed", total=5, stalled=[], human_required=7)
        assert any("没推负责人" in x and "7" in x for x in dp.check(db, now=later))
        audit.record(db, actor="platform", action=dp.OWNER_ACTION, result="allowed", total=7, pushed=7)
        assert not any("没推负责人" in x for x in dp.check(db))
        audit.record(db, actor="platform", action=dp.ACTION, result="allowed", total=5, stalled=[], human_required=0)
        assert not any("没推负责人" in x for x in dp.check(db, now=later))


def test_cli_check_returns_1_on_alert(monkeypatch, capsys):
    import argparse

    from app.cli import kb as cli_kb

    monkeypatch.setattr(dp, "check", lambda db, max_hours=3: ["知识在审去向停滞：虚拟"])
    assert cli_kb.kb_disposition_check(argparse.Namespace(hours=3)) == 1
    monkeypatch.setattr(dp, "check", lambda db, max_hours=3: [])
    assert cli_kb.kb_disposition_check(argparse.Namespace(hours=3)) == 0


# ---- #2299 N11：派包为 0 / 没有待回传的期间，重采 REFETCH_DAYS 驳回暂停计时 ----

def test_refetch_window_excludes_paused_days(_wl):
    v, rows = _v(source_detail=_URL_DETAIL), [_sf(stuck=["no_file"])]
    st = {"kind": dp.REFETCH, "since": _ago(9), "refetch_at": _ago(9), "refetch_tick": _ago(0.04)}
    assert dp.classify(v, rows, [], st).kind == dp.REJECT
    st["refetch_paused"] = 3                                     # 9 天里 3 天派包为 0：只算 6 天，不驳回
    assert dp.classify(v, rows, [], st).kind == dp.REFETCH


def test_refetch_window_paused_while_no_open_pack(_wl):
    v, rows = _v(source_detail=_URL_DETAIL), [_sf(stuck=["no_file"])]
    st = {"kind": dp.REFETCH, "since": _ago(9), "refetch_at": _ago(9), "refetch_tick": _ago(5)}
    assert dp.classify(v, rows, [], st, dispatch_idle=True).kind == dp.REFETCH    # 上次记点以来派包为 0，不计
    assert dp.classify(v, rows, [], st, dispatch_idle=False).kind == dp.REJECT
    legacy = {"kind": dp.REFETCH, "since": _ago(9), "refetch_at": _ago(9)}         # 存量状态没有记点：派包为 0 时整段不计
    assert dp.classify(v, rows, [], legacy, dispatch_idle=True).kind == dp.REFETCH


def test_execute_accumulates_pause_only_when_no_open_pack(monkeypatch):
    from app.kb import gap_pool
    from app.models import KbDispatchPack

    host = f"dsp-{secrets.token_hex(3)}.example.gov.cn"
    monkeypatch.setattr(sources, "_registry_whitelist", lambda: (f"https://{host}/",))
    monkeypatch.setattr(dp, "_whitelist", lambda db: (f"https://{host}/",))
    with SessionLocal() as db:
        for p in db.scalars(select(KbDispatchPack).where(KbDispatchPack.status.in_(gap_pool.PACK_OPEN))):
            p.status = "passed"
        db.commit()
        assert dp.dispatch_idle(db)
        vid = _make(db, _v(source_detail=f"原网址 https://{host}/a.pdf"), _sf(stuck=["no_file"]))
        dp.execute(db, "platform")
        r = dp._state_row(db, vid)
        st = dp.state(db, vid)
        r.findings = {"disposition": {**st, "refetch_at": _ago(9), "since": _ago(9), "refetch_tick": _ago(3)}}
        db.commit()
        dp.execute(db, "platform")                                   # 派包为 0：这 3 天记为暂停，9-3 < 7 不驳回（别卡在 7 天边界上）
        assert db.get(KbVersion, vid).status == "in_review"
        st = dp.state(db, vid)
        assert 2.9 < st["refetch_paused"] < 3.1 and st["refetch_tick"]
        db.add(KbDispatchPack(code=f"PK-T{secrets.token_hex(3)}", batch="2026-W52", gap_ids=[], urls=[]))
        db.commit()
        assert not dp.dispatch_idle(db)
        r = dp._state_row(db, vid)
        r.findings = {"disposition": {**st, "refetch_paused": 1, "refetch_tick": _ago(1)}}
        db.commit()
        dp.execute(db, "platform")                                   # 有待回传的包：照常计时，9-1 > 7 驳回
        assert db.get(KbVersion, vid).status == "rejected"


# ---- #2298 N10：文号卡点按原件一次处置 ----

def test_code_stuck_of_settled_doc_goes_agent_not_refetch(_wl):
    v = _v(source_detail=_URL_DETAIL)
    rows = [_code_sf("not_in_text", sha256="s1")]
    assert dp.classify(v, rows, [source_fill.REVIEWER]).kind == dp.REFETCH
    d = dp.classify(v, rows, [source_fill.REVIEWER], settled={("虚拟办法", "s1")})
    assert d.kind == dp.AGENT and "整份" in d.why
    assert dp.classify(v, rows, [source_fill.REVIEWER], settled={("虚拟办法", "s2")}).kind == dp.REFETCH
    both = [_sf(stuck=["code", "boundary"], code_check="empty", code_rule=source_fill.CODE_RULE, sha256="s1")]
    assert dp.classify(v, both, [source_fill.REVIEWER], settled={("虚拟办法", "s1")}).kind == dp.MANUAL


def test_summary_reports_code_stuck_doc_counts():
    got = [dp.classify(_v(ref=ref), [_code_sf(cc)], [source_fill.REVIEWER])
           for ref, cc in (("甲", "empty"), ("甲", "empty"), ("乙", "empty"), ("丙", "shape"))]
    r = dp._reasons(got)
    assert r["fill_code_by"] == {"empty": 3, "shape": 1}
    assert r["fill_code_docs"] == {"empty": 2, "shape": 1}


def test_disposition_all_reads_settled_docs():
    with SessionLocal() as db:
        ref = f"虚拟定号办法{secrets.token_hex(3)}"
        done = _v(ref=ref)
        _make(db, done, _sf(stuck=[], filled={"code": "虚拟令第1号"}, sha256="s9"))
        r = db.scalar(dp.select(KbReview).where(KbReview.version_id == done.id))
        r.decision, done.status = "approve", "published"
        db.commit()
        vid = _make(db, _v(ref=ref), _code_sf(sha256="s9"))
        assert (ref, "s9") in source_fill.settled_docs(db)
        assert dp.disposition_all(db)[vid].kind == dp.AGENT


# ---- #2300 N12：人工卡超 30 天无人处理按类别批量驳回；须人担责的每天挑 10 条推负责人 ----

def _old(days: float, **kw) -> KbVersion:
    return _v(submitted_at=utcnow() - timedelta(days=days), **kw)


def test_manual_card_over_30_days_rejected_by_category_even_human():
    d = dp.classify(_old(31, candidate_result="returned"), [], ["expert1"], _man(31),
                    human_at=utcnow() - timedelta(days=31))
    assert d.kind == dp.REJECT and d.reason == dp.EXPIRED and d.sub == "human"
    assert "30 天" in d.why and "不删除" in d.why
    rows = [_sf(stuck=["code", "boundary"], code_check={}, code_rule=source_fill.CODE_RULE)]
    d = dp.classify(_old(40), rows, [source_fill.REVIEWER], None)         # #2353：资质边界类不批量驳回
    assert d.kind == dp.MANUAL and d.reason == dp.BOUNDARY
    d = dp.classify(_old(40), [_sf(stuck=["timely"])], [source_fill.REVIEWER], None)   # 存量老卡首轮即批量驳回
    assert d.kind == dp.REJECT and d.sub == "fill_stuck"
    d = dp.classify(_old(20, candidate_result="returned"), [], ["expert1"], _man(20))
    assert d.kind == dp.MANUAL and d.overdue                              # 不到 30 天：仍只升级


def test_recent_human_action_restarts_30_day_clock():
    v = _old(40, candidate_result="returned")
    d = dp.classify(v, [], ["expert1"], _man(10), human_at=utcnow() - timedelta(days=3))
    assert d.kind == dp.MANUAL
    d = dp.classify(v, [], ["expert1"], _man(10), human_at=utcnow() - timedelta(days=31))
    assert d.kind == dp.REJECT and d.reason == dp.EXPIRED


def test_non_manual_old_versions_not_expired():
    d = dp.classify(_old(40), [], [], None)                                # Agent 补全不是人工卡
    assert d.kind == dp.AGENT


def test_execute_expired_rejects_and_audits_only_category_counts(monkeypatch):
    from app.models import AuditLog

    monkeypatch.setattr(source_fill, "enqueue_daily", lambda db: 0)
    with SessionLocal() as db:
        a = _make(db, _old(35, retired=True))
        b = _make(db, _old(5, retired=True))
        out = dp.execute(db, "platform")
        assert out["manual_expired_by"].get("human", 0) >= 1
        assert db.get(KbVersion, a).status == "rejected"                      # 驳回不删除
        assert db.get(KbVersion, b).status == "in_review"
        detail = db.scalar(select(AuditLog.detail).where(AuditLog.action == dp.ACTION).order_by(AuditLog.id.desc()))
        assert '"manual_expired_by"' in detail and "虚拟办法" not in detail
        assert any("30 天" in x and "批量驳回" in x for x in dp.check(db))


def test_owner_digest_picks_oldest_human_required_up_to_10(monkeypatch):
    from app.models import AuditLog

    monkeypatch.setattr(source_fill, "enqueue_daily", lambda db: 0)
    with SessionLocal() as db:
        for vid in db.scalars(select(KbVersion.id).where(KbVersion.status == "in_review")):
            db.get(KbVersion, vid).status = "rejected"                       # 只看本测试造的数
        db.commit()
        ids = [_make(db, _old(20 - i, retired=True)) for i in range(12)]
        _make(db, _old(25, doc_type="SOP", ref=""))                           # no_ref 不是须人担责
        got = dp.owner_digest(db)
        assert [x["version_id"] for x in got["items"]] == ids[:10]           # 最老的先推，至多 10 条
        assert got["total"] == 12 and got["items"][0]["reason"] == "human"
        assert got["items"][0]["days_left"] == 10
        text = dp.owner_text(got)
        assert "须人担责" in text and "12" in text and len(text.splitlines()) == 11
        detail = db.scalar(select(AuditLog.detail).where(AuditLog.action == dp.OWNER_ACTION)
                           .order_by(AuditLog.id.desc()))
        assert '"pushed": 10' in detail and "虚拟办法" not in detail


def test_cli_owner_prints_digest(monkeypatch, capsys):
    import argparse

    from app.cli import kb as cli_kb

    monkeypatch.setattr(dp, "owner_digest", lambda db, n=10: {"total": 0, "items": [], "by_reason": {}})
    assert cli_kb.kb_disposition_owner(argparse.Namespace(n=10, json=False)) == 0
    assert "没有" in capsys.readouterr().out


# ---- #2353（12-29 拍板 2、4）：Agent 抽检退回直接驳回并回流；资质用语卡点须人担责、不到期驳回；须人的逐条有责任人 ----

from app.kb import agent_sample  # noqa: E402
from app.models import KbReviewAssignment  # noqa: E402


def _sample_f() -> dict:
    ok = {"pass": True, "reason": "对"}
    return {"verdict": "failed", "problem": "第二款漏字", "checks": {
        "clause_no": ok, "complete": ok, "single": ok, "guard": ok, "faithful": {"pass": False, "reason": "漏字"}}}


def test_agent_returned_rejected_with_reason_not_manual():
    d = dp.classify(_v(candidate_result="returned"), [], [agent_sample.REVIEWER], sample=_sample_f())
    assert d.kind == dp.REJECT and d.reason == dp.RETURNED and d.sub == "faithful"
    assert agent_sample.CHECKS["faithful"] in d.why and "第二款漏字" in d.why and "回流" in d.why
    d = dp.classify(_v(candidate_result="returned"), [], [])               # 没有抽检记录也驳回，类别 unknown
    assert d.kind == dp.REJECT and d.sub == "unknown"
    assert dp._reasons([dp.classify(_v(candidate_result="returned"), [], [], sample=_sample_f())])["returned_by"] == {
        "faithful": 1}


def test_human_returned_and_retired_stay_manual():
    assert dp.classify(_v(candidate_result="returned"), [], ["expert1"]).reason == "human"
    assert dp.classify(_v(candidate_result="returned", retired=True), [], []).reason == "human"


def test_boundary_card_is_human_required_and_never_deadline_rejected():
    assert dp.BOUNDARY in dp.HUMAN_REASONS and dp.DEADLINE_EXIT[dp.BOUNDARY] == "escalate"
    rows = [_sf(stuck=["boundary", "timely"])]
    d = dp.classify(_v(), rows, [source_fill.REVIEWER], _man(dp.MANUAL_DAYS[dp.BOUNDARY] + 1))
    assert d.kind == dp.MANUAL and d.reason == dp.BOUNDARY and d.overdue           # 到期只升级
    d = dp.classify(_old(60), rows, [source_fill.REVIEWER], _man(60))
    assert d.kind == dp.MANUAL and d.reason == dp.BOUNDARY                         # 30 天也不批量驳回


def test_execute_rejects_agent_returned_and_feeds_back_gap(monkeypatch):
    from app.models import AuditLog

    host = f"dsp-{secrets.token_hex(3)}.example.gov.cn"
    url = f"https://{host}/r.pdf"
    monkeypatch.setattr(sources, "_registry_whitelist", lambda: (f"https://{host}/",))
    monkeypatch.setattr(dp, "_whitelist", lambda db: (f"https://{host}/",))
    monkeypatch.setattr(source_fill, "enqueue_daily", lambda db: 0)
    with SessionLocal() as db:
        vid = _make(db, _v(candidate_result="returned", source_detail=f"原网址 {url}"))
        db.add(KbReview(version_id=vid, reviewer=agent_sample.REVIEWER, review_role=agent_sample.ROLE,
                        decision="reject", comment="Agent 抽检：不通过", findings=_sample_f()))
        db.commit()
        out = dp.execute(db, "platform")
        assert db.get(KbVersion, vid).status == "rejected"
        assert out["returned_by"].get("faithful", 0) >= 1
        rv = db.scalar(select(KbReview).where(KbReview.version_id == vid, KbReview.review_role == "platform"))
        assert rv.decision == "reject" and "第二款漏字" in rv.comment
        gap = db.scalar(select(KbGap).where(KbGap.gap_key == url))
        assert gap is not None and f"returned-{vid}" in gap.events
        detail = db.scalar(select(AuditLog.detail).where(AuditLog.action == dp.ACTION).order_by(AuditLog.id.desc()))
        assert '"returned_by"' in detail and "第二款漏字" not in detail and "虚拟办法" not in detail


def test_owner_digest_gives_each_human_card_an_owner(monkeypatch):
    monkeypatch.setattr(source_fill, "enqueue_daily", lambda db: 0)
    with SessionLocal() as db:
        for vid in db.scalars(select(KbVersion.id).where(KbVersion.status == "in_review")):
            db.get(KbVersion, vid).status = "rejected"
        db.commit()
        a = _make(db, _old(9, retired=True))
        b = _old(8, retired=True)
        b.item.owner = "expert-owner"
        b = _make(db, b)
        c = _make(db, _old(7), _sf(stuck=["boundary"]))
        db.add(KbReviewAssignment(version_id=a, assignee="expert-assigned"))
        db.commit()
        got = dp.owner_digest(db)
        own = {x["version_id"]: x["owner"] for x in got["items"]}
        assert own == {a: "expert-assigned", b: "expert-owner", c: ""} and got["unowned"] == 1
        assert next(x for x in got["items"] if x["version_id"] == c)["days_left"] is None
        text = dp.owner_text(got)
        assert "责任人 expert-assigned" in text and "未派，负责人定" in text and "资质边界不到期驳回" in text
