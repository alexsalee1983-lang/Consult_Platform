"""五期 A74：分析页专家判断台——六类判断、签 D3/D4 入口、例外说明与口径判断记成已处理卡。只用虚拟数据。"""
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Confirmation, Finding, Project
from app.project import analysis_desk as desk

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    yield code, c
    c.__exit__(None, None, None)


def _seed(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add_all([
            # 拿不准：草稿、没有证据编号；规则优先级 中（高 + 低 = 2）与标的 高 不一致；不符合且高 → 口径敏感
            Finding(project_id=p.id, fid="F-01", control_code="G-01", domain="值守", item="7×24 值守", current="夜间无人值守",
                    conclusion="unmet", impact="高", likelihood="低", priority="高", status="draft"),
            # 证据不足
            Finding(project_id=p.id, fid="F-02", control_code="G-02", domain="告警", item="统一工单", current="未见",
                    conclusion="insufficient", impact="中", likelihood="中", priority="中", status="confirmed",
                    evidence_refs=["O-02"]),
            # 已签署不进队列
            Finding(project_id=p.id, fid="F-03", control_code="G-03", domain="度量", item="指标", current="无",
                    conclusion="unmet", impact="高", likelihood="高", priority="低", status="signed"),
            Confirmation(project_id=p.id, kind="来源冲突", title="值班制度两份资料说法不一", agent="差距分析 Agent"),
            Confirmation(project_id=p.id, kind="证据不足", title="缺告警处置记录", agent="差距分析 Agent"),
            Confirmation(project_id=p.id, kind="客户意见", title="客户认为 F-01 表述过重", agent="客户意见回路",
                         deliverable_code="D4", options=[{"key": "A", "text": "采纳"}, {"key": "B", "text": "不采纳"}]),
            Confirmation(project_id=p.id, kind="客户意见", title="D5 客户意见", agent="客户意见回路", deliverable_code="D5"),
            Confirmation(project_id=p.id, kind="方案取舍", title="值班外包还是自建", agent="方案设计 Agent"),
        ])
        db.commit()


def test_rule_priority():
    assert desk.rule_priority("高", "高") == "高" and desk.rule_priority("高", "中") == "高"
    assert desk.rule_priority("高", "低") == "中" and desk.rule_priority("低", "中") == "低"
    assert desk.rule_priority("", "高") == ""


def test_classify_facts():
    facts = [{"source": "fact", "owner": "consultant", "conflict": True},
             {"source": "fact", "owner": "client", "conflict": False},
             {"source": "fact", "owner": "consultant", "conflict": False},
             {"source": "fact", "owner": "consultant", "conflict": False}]
    g, other = desk.classify(facts, [], set(), {})
    assert [x["count"] for x in g["conflict"]] == [1] and [x["count"] for x in g["evidence"]] == [1]
    assert [x["count"] for x in g["unsure"]] == [2] and other == []


def test_view_six_groups_and_sign(proj):
    code, c = proj
    _seed(code)
    r = c.get(f"/api/projects/{code}/analysis-desk")
    assert r.status_code == 200, r.text
    v = r.json()
    g = {x["key"]: x for x in v["groups"]}
    assert [x["name"] for x in v["groups"]] == ["矛盾定案", "证据不足处置", "拿不准的发现", "优先级例外", "客户口径敏感点", "客户异议"]
    assert [x["action"] for x in v["groups"]] == ["定案", "补证", "认可", "例外说明", "改口径", "回应异议"]
    assert [x["title"] for x in g["conflict"]["items"]] == ["值班制度两份资料说法不一"]
    assert [x.get("title") or x.get("fid") for x in g["evidence"]["items"]] == ["缺告警处置记录", "F-02"]
    assert [x["fid"] for x in g["unsure"]["items"]] == ["F-01"]
    assert [(x["fid"], x["rule_priority"]) for x in g["priority"]["items"]] == [("F-01", "中")]
    assert [x["fid"] for x in g["wording"]["items"]] == ["F-01"]
    assert [x["title"] for x in g["objection"]["items"]] == ["客户认为 F-01 表述过重"]
    assert sorted(x["title"] for x in v["other"]) == ["D5 客户意见", "值班外包还是自建"]
    sign = {s["code"]: s for s in v["sign"]}
    assert set(sign) == {"D3", "D4"} and sign["D4"]["blocking"] >= 4 and sign["D4"]["exists"] is True
    assert v["history"] == []


def test_actions_record_and_leave_queue(proj):
    code, c = proj
    _seed(code)
    base = f"/api/projects/{code}/analysis-desk/findings"
    assert c.post(f"{base}/F-01", json={"action": "exception"}).status_code == 422          # 须写理由
    assert c.post(f"{base}/F-01", json={"action": "bogus"}).status_code == 422
    assert c.post(f"{base}/F-03", json={"action": "confirm"}).status_code == 409           # 已签署
    assert c.post(f"{base}/F-09", json={"action": "confirm"}).status_code == 404
    r = c.post(f"{base}/F-01", json={"action": "exception", "reason": "客户已有夜班外包合同"})
    assert r.status_code == 201 and r.json()["op"] == "exception"
    assert c.post(f"{base}/F-01", json={"action": "wording"}).status_code == 422             # 不改也不保持
    r = c.post(f"{base}/F-01", json={"action": "wording", "fields": {"current": "夜间值守待加强"}})
    assert r.status_code == 201 and r.json()["op"] == "wording_edit"
    assert c.post(f"{base}/F-01", json={"action": "confirm"}).status_code == 201
    v = c.get(f"/api/projects/{code}/analysis-desk").json()
    g = {x["key"]: x for x in v["groups"]}
    assert g["unsure"]["items"] == [] and g["priority"]["items"] == [] and g["wording"]["items"] == []
    assert {h["kind"] for h in v["history"]} == {"优先级例外", "口径敏感"}
    assert {h["choice_text"] for h in v["history"]} == {"保持例外", "已改口径"}
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        f1 = db.scalar(select(Finding).where(Finding.project_id == p.id, Finding.fid == "F-01"))
        assert f1.status == "confirmed" and f1.current == "夜间值守待加强"
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "analysis.judgment",
                                                      AuditLog.project_code == code)))
        assert len(logs) == 3 and all("客户已有" not in str(x.detail) for x in logs)


def test_exception_can_change_priority(proj):
    code, c = proj
    _seed(code)
    r = c.post(f"/api/projects/{code}/analysis-desk/findings/F-01",
               json={"action": "exception", "reason": "按规则调整为中", "priority": "中"})
    assert r.status_code == 201 and r.json()["op"] == "exception_change"
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert db.scalar(select(Finding.priority).where(Finding.project_id == p.id, Finding.fid == "F-01")) == "中"
        rec = db.scalar(select(Confirmation).where(Confirmation.project_id == p.id, Confirmation.kind == "优先级例外"))
        assert rec.status == "resolved" and rec.choice == "B" and rec.title.startswith("F-01 ")
