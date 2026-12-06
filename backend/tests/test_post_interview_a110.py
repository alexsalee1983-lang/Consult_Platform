"""六期 A110：访谈后补充（问答型）——矛盾定案、口径敏感点、低置信确认、启动会待定项。只用虚拟数据。"""
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import (AuditLog, Confirmation, Finding, Meeting, MeetingEvent, MeetingItem, Project, SurveyAnswer,
                        SurveyPack)

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    yield code, c
    c.__exit__(None, None, None)


def _ans(p: Project, pack: SurveyPack, qid: str, control: str, status: str, role: str, value: str = "A",
         conflict: bool = False) -> SurveyAnswer:
    return SurveyAnswer(project_id=p.id, pack_id=pack.id, qid=qid, control=control, respondent_role=role,
                        kind="closed", value=value, fact_status=status, conflict=conflict)


def _seed(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        pack = SurveyPack(project_id=p.id, code="P-01", pack_hash="0" * 64, tier="standard", qids=[], created_by="t")
        db.add(pack)
        m = Meeting(project_id=p.id, kind="kickoff", status="confirmed", created_by="t")
        db.add(m)
        db.flush()
        item = MeetingItem(meeting_id=m.id, category="D", key="selfeval_by", label="自评回收日期",
                           suggested="第二周周五", result="pending")
        db.add(item)
        db.flush()
        db.add_all([
            MeetingEvent(project_id=p.id, meeting_id=m.id, item_id=item.id, target="issues"),
            # 口径敏感：不符合 + 高优先级
            Finding(project_id=p.id, fid="F-01", control_code="G-01", domain="值守", item="7×24 值守",
                    current="夜间无人值守", conclusion="unmet", impact="高", likelihood="高", priority="高",
                    recommendation="建立夜间值守", evidence_refs=["O-01"]),
            Finding(project_id=p.id, fid="F-02", control_code="G-02", domain="告警", item="统一工单", current="已建",
                    conclusion="met", impact="低", likelihood="低", evidence_refs=["O-02"]),
            # 矛盾：同题两个角色说法不一
            _ans(p, pack, "Q-04", "G-04", "pending", "运营负责人", "A", conflict=True),
            _ans(p, pack, "Q-04", "G-04", "pending", "网络负责人", "B", conflict=True),
            # 低置信：只有一个角色的待确认事实
            _ans(p, pack, "Q-05", "G-05", "pending", "运营负责人"),
            # 已确认：不问
            _ans(p, pack, "Q-02", "G-02", "confirmed", "运营负责人"),
        ])
        db.commit()


def _view(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}/post-interview")
    assert r.status_code == 200, r.text
    return r.json()


def test_view_lists_four_kinds_with_evidence_and_options(proj):
    code, c = proj
    _seed(code)
    v = _view(c, code)
    kinds = {q["kind"]: q for q in v["questions"]}
    assert set(kinds) == {"conflict", "wording", "low_conf", "pending"}
    assert v["open"] == 4
    for q in v["questions"]:
        assert q["evidence"], q                             # 逐处给证据编号
        keys = [o["key"] for o in q["options"]]
        assert len(keys) >= 2
    assert "evidence" in [o["key"] for o in kinds["conflict"]["options"]]       # 含“再补证”
    assert "evidence" in [o["key"] for o in kinds["low_conf"]["options"]]
    assert kinds["wording"]["id"] == "w:F-01"
    assert "自评回收日期" in kinds["pending"]["title"]
    text = str(v)
    assert "测评结论" not in text and "认证结论" not in text


def test_answer_conflict_low_conf_pending_and_wording(proj):
    code, c = proj
    _seed(code)
    base = f"/api/projects/{code}/post-interview"
    qs = {q["kind"]: q for q in _view(c, code)["questions"]}
    assert c.post(f"{base}/x:1", json={"choice": "confirm"}).status_code == 404
    assert c.post(f"{base}/{qs['pending']['id']}", json={"choice": "bogus"}).status_code == 422
    assert c.post(f"{base}/{qs['pending']['id']}", json={"choice": "change"}).status_code == 422   # 改为…须写值
    # 矛盾定案：以网络负责人说法为准
    pick = next(o["key"] for o in qs["conflict"]["options"] if "网络负责人" in o["text"])
    r = c.post(f"{base}/{qs['conflict']['id']}", json={"choice": pick})
    assert r.status_code == 201, r.text
    # 低置信：再补证
    assert c.post(f"{base}/{qs['low_conf']['id']}", json={"choice": "evidence"}).status_code == 201
    # 启动会待定项：改为…
    r = c.post(f"{base}/{qs['pending']['id']}", json={"choice": "change", "value": "第三周周三"})
    assert r.status_code == 201, r.text
    # 口径：保持原文
    assert c.post(f"{base}/{qs['wording']['id']}", json={"choice": "keep"}).status_code == 201
    v = _view(c, code)
    assert v["open"] == 0 and len(v["history"]) == 4
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        q4 = {a.respondent_role: a.fact_status for a in db.scalars(select(SurveyAnswer).where(
            SurveyAnswer.project_id == p.id, SurveyAnswer.qid == "Q-04"))}
        assert q4 == {"网络负责人": "confirmed", "运营负责人": "superseded"}
        q5 = db.scalar(select(SurveyAnswer).where(SurveyAnswer.project_id == p.id, SurveyAnswer.qid == "Q-05"))
        assert q5.fact_status == "evidence"
        ev = db.scalar(select(MeetingEvent).where(MeetingEvent.project_id == p.id))
        assert ev.status == "done" and ev.consumed_at is not None
        recs = list(db.scalars(select(Confirmation).where(Confirmation.project_id == p.id,
                                                          Confirmation.kind == "访谈后补充")))
        assert len(recs) == 3 and all(x.status == "resolved" for x in recs)
        assert any("第三周周三" in (x.resolution or "") for x in recs)
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "post_interview.answer")))
        assert len(logs) == 4 and "第三周周三" not in str([x.detail for x in logs])


def test_value_guard_blocks_secrets(proj):
    code, c = proj
    _seed(code)
    q = next(x for x in _view(c, code)["questions"] if x["kind"] == "pending")
    r = c.post(f"/api/projects/{code}/post-interview/{q['id']}",
               json={"choice": "change", "value": "口令 password=Abc12345!"})
    assert r.status_code == 422


def test_non_member_404(proj):
    code, _ = proj
    other = create_user(("consultant",), {})
    with logged_in_client(app, other) as c2:
        assert c2.get(f"/api/projects/{code}/post-interview").status_code == 404


def _seed_f(code: str, key: str, label: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        m = Meeting(project_id=p.id, kind="kickoff", status="confirmed", created_by="t")
        db.add(m)
        db.flush()
        item = MeetingItem(meeting_id=m.id, category="F", key=key, label=label, suggested="按原口径", result="pending")
        db.add(item)
        db.flush()
        db.add(MeetingEvent(project_id=p.id, meeting_id=m.id, item_id=item.id, target="issues"))
        db.commit()


def test_pending_expectation_change_becomes_customization(proj):
    """F 类（期望与约束）待定项定为“改为…”：同步写一条 A30 定制项（启动会回流层，直接生效）；D 类不写。"""
    from app.models import Customization
    code, c = proj
    _seed(code)
    _seed_f(code, "sensitive", "口径敏感点")
    base = f"/api/projects/{code}/post-interview"
    pend = [q for q in _view(c, code)["questions"] if q["kind"] == "pending"]
    by_title = {q["title"]: q["id"] for q in pend}
    r = c.post(f"{base}/{by_title['启动会待定：口径敏感点']}",
               json={"choice": "change", "value": "报告统一称“值守缺口”，不用“失职”"})
    assert r.status_code == 201, r.text
    assert c.post(f"{base}/{by_title['启动会待定：自评回收日期']}",
                  json={"choice": "change", "value": "第三周周三"}).status_code == 201
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        items = list(db.scalars(select(Customization).where(Customization.project_id == p.id)))
        assert len(items) == 1
        it = items[0]
        assert it.source == "meeting" and it.status == "active" and it.kind == "wording"
        assert "值守缺口" in it.text and "第三周周三" not in it.text
    r = c.get(f"/api/projects/{code}/customizations")
    assert r.status_code == 200 and "启动会回流" in r.text
