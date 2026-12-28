"""六期 A222（#1520）：会议条目速记标签与回流一键分发底座。

总成 v3.2 5.6：会后回流预览核对去向 → 一键提交，分发到全景、回收台账、我的任务、变更登记册、项目口径；
分发是程序规则，提交是一个事务；提交后只能追加更正。虚拟客户数据；项目用 test_deliverables._new_project 现建。
"""
import json
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.main import app
from app.models import (AuditLog, ChangeOrder, Deliverable, DeliverableSection, MaterialReceipt, Meeting, MeetingItem,
                        Project, ProjectFact, ProjectTerm, SectionVersion)
from app.project import materials

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_meetings_a103 import _mark_rest, _open


@pytest.fixture()
def proj():
    code = _new_project()
    mu = create_user(("consultant",), {code: "member"})
    member = logged_in_client(app, mu)
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    yield code, member, pm, mu[0]
    member.__exit__(None, None, None)
    pm.__exit__(None, None, None)


def _note(c, code: str, mid: int, text: str) -> dict:
    r = c.post(f"/api/projects/{code}/meetings/{mid}/notes", json={"text": text})
    assert r.status_code == 201, r.text
    return r.json()


def _tag(c, code: str, mid: int, iid: int, status: int = 200, **body) -> dict:
    r = c.post(f"/api/projects/{code}/meetings/{mid}/items/{iid}/tag", json=body)
    assert r.status_code == status, r.text
    return r.json()


def _material(code: str) -> str:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return materials.items(p)[0].code


def _pid(code: str) -> int:
    with SessionLocal() as db:
        return db.scalar(select(Project.id).where(Project.code == code))


def _cards(c, code: str, kind: str) -> list[dict]:
    r = c.get("/api/my-tasks")
    assert r.status_code == 200, r.text
    return [t for t in r.json()["tasks"] if t["kind"] == kind and t["project_code"] == code]


def test_tags_coexist_with_categories(proj):
    code, member, _, _ = proj
    m = _open(member, code)
    item = next(i for i in m["items"] if i["category"] == "A")
    out = _tag(member, code, m["id"], item["id"], tags=["decision", "risk", "opinion", "action", "sensitive"])
    assert out["category"] == "A" and set(out["tag_keys"]) == {"decision", "risk", "opinion", "action", "sensitive"}
    assert set(out["tags"]) == {"客户意见", "决定", "行动项", "风险", "敏感措辞"}          # A228 前端按中文名读
    assert {t["key"] for t in member.get(f"/api/projects/{code}/meetings/{m['id']}").json()["tag_names"]} >= {"risk"}
    _tag(member, code, m["id"], item["id"], 422, tags=["nope"])
    _tag(member, code, m["id"], item["id"], 422, tags=["risk"], dest="nowhere")
    _tag(member, code, m["id"], item["id"], 422, tags=["decision"], dest="facts", dest_ref="no.such")
    _tag(member, code, m["id"], item["id"], 422, tags=["decision"], dest="facts", dest_ref="scope.scope")   # 只读走变更
    _tag(member, code, m["id"], item["id"], 422, tags=["action"], owner="someone_else")                     # 非成员


def test_commit_dispatches_to_five_places_in_one_transaction(proj):
    code, member, pm, mname = proj
    m = _open(member, code)
    mid = m["id"]
    late = (clock.today() - timedelta(days=1)).isoformat()
    act = _note(member, code, mid, "客户接口人下周一前提供资产清单")
    _tag(member, code, mid, act["id"], tags=["action"], owner=mname, due_on=late)
    op = _note(member, code, mid, "客户希望报告少用缩写")
    _tag(member, code, mid, op["id"], tags=["opinion"])
    risk = _note(member, code, mid, "值班人手不足")
    _tag(member, code, mid, risk["id"], tags=["risk"])
    mat = _material(code)
    led = _note(member, code, mid, "资料清单第一项月底给")
    _tag(member, code, mid, led["id"], tags=["decision"], dest="ledger", dest_ref=mat, due_on="2027-01-08")
    chg = _note(member, code, mid, "增加一次管理层汇报")
    _tag(member, code, mid, chg["id"], tags=["decision"], as_change=True)

    pv = member.get(f"/api/projects/{code}/meetings/{mid}/reflow")
    assert pv.status_code == 200, pv.text
    dests = {r["id"]: r["dest"] for r in pv.json()["items"]}
    assert dests[act["id"]] == "task" and dests[op["id"]] == "voice" and dests[risk["id"]] == "facts"
    assert dests[led["id"]] == "ledger" and dests[chg["id"]] == ""
    assert next(r for r in pv.json()["items"] if r["id"] == chg["id"])["as_change"]
    assert not pv.json()["committed"]

    r = member.post(f"/api/projects/{code}/meetings/{mid}/reflow/commit")
    assert r.status_code == 200, r.text
    assert r.json()["committed"] and r.json()["counts"]["facts"] == 1
    pid = _pid(code)
    with SessionLocal() as db:
        fact = db.scalar(select(ProjectFact).where(ProjectFact.project_id == pid, ProjectFact.key == "risks.risks"))
        assert fact is not None and "值班人手不足" in fact.value and fact.source_type == "meeting"
        rec = db.scalar(select(MaterialReceipt).where(MaterialReceipt.project_id == pid,
                                                      MaterialReceipt.item_code == mat))
        assert rec is not None and rec.due_on == date(2027, 1, 8)
        assert db.scalar(select(ChangeOrder).where(ChangeOrder.project_id == pid,
                                                   ChangeOrder.request == "增加一次管理层汇报")) is not None
        t = db.scalar(select(ProjectTerm).where(ProjectTerm.project_id == pid, ProjectTerm.kind == "opinion"))
        assert t is not None and t.source == "会议" and t.name == "客户希望报告少用缩写"
        assert db.get(Meeting, mid).reflowed_at is not None
        logs = list(db.scalars(select(AuditLog).where(AuditLog.project_code == code)))
    dump = json.dumps([lg.detail for lg in logs], ensure_ascii=False, default=str)
    for text in ("资产清单", "少用缩写", "值班人手", "管理层汇报"):
        assert text not in dump
    assert "meeting.reflow" in {lg.action for lg in logs}

    # 我的任务：行动项给负责人，可点回那一条，逾期冒泡；标完成即收
    cards = _cards(member, code, "meeting_action")
    assert len(cards) == 1 and cards[0]["link"].endswith("?stage=post") and cards[0]["layer"] == "today"
    assert not _cards(pm, code, "meeting_action")
    # 提交后只能追加更正
    assert member.post(f"/api/projects/{code}/meetings/{mid}/reflow/commit").status_code == 409
    _tag(member, code, mid, op["id"], 409, tags=["risk"])
    assert member.post(f"/api/projects/{code}/meetings/{mid}/items/{act['id']}/done").status_code == 200
    assert not _cards(member, code, "meeting_action")


def test_failure_rolls_back_everything(proj):
    code, member, _, _ = proj
    m = _open(member, code)
    mid = m["id"]
    risk = _note(member, code, mid, "上线窗口紧")
    _tag(member, code, mid, risk["id"], tags=["risk"])
    op = _note(member, code, mid, "客户希望" + "报告" * 40)              # 超过项目口径字数上限，分发时才失败
    _tag(member, code, mid, op["id"], tags=["opinion"])
    r = member.post(f"/api/projects/{code}/meetings/{mid}/reflow/commit")
    assert r.status_code == 422, r.text
    pid = _pid(code)
    with SessionLocal() as db:
        assert db.scalar(select(ProjectFact).where(ProjectFact.project_id == pid)) is None
        assert db.scalar(select(ProjectTerm).where(ProjectTerm.project_id == pid, ProjectTerm.kind == "opinion")) is None
        assert db.get(Meeting, mid).reflowed_at is None


def _written_with_fact(code: str, dcode: str, owner: str, seqs: tuple[int, ...]) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == dcode))
        d.updated_by = owner
        for seq in seqs:
            s = DeliverableSection(deliverable_id=d.id, seq=seq, title=f"第{seq}章", current_version=1, created_by=owner)
            db.add(s)
            db.flush()
            db.add(SectionVersion(section_id=s.id, version=1, body="正文", body_sha="0" * 64, author=owner,
                                  sources={"facts": {"risks.risks": 0}}))
        db.commit()


def test_one_summary_card_per_affected_file(proj):
    code, member, pm, mname = proj
    _written_with_fact(code, "D4", mname, (1, 2))
    m = _open(member, code)
    risk = _note(member, code, m["id"], "外包团队流动大")
    _tag(member, code, m["id"], risk["id"], tags=["risk"])
    assert member.post(f"/api/projects/{code}/meetings/{m['id']}/reflow/commit").status_code == 200
    cards = _cards(member, code, "reflow_stale")
    assert len(cards) == 1 and "2 段" in cards[0]["title"] and "d=D4" in cards[0]["link"]
    assert not _cards(pm, code, "reflow_stale")


def test_unreflowed_meeting_bubbles_to_manager(proj):
    code, member, pm, _ = proj
    m = _open(member, code)
    n = _note(member, code, m["id"], "客户希望周报固定周五发")
    _tag(member, code, m["id"], n["id"], tags=["opinion"])
    _mark_rest(member, code, m)
    assert pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm").status_code == 200
    assert len(_cards(pm, code, "meeting_reflow")) == 1
    assert member.post(f"/api/projects/{code}/meetings/{m['id']}/reflow/commit").status_code == 200
    assert not _cards(pm, code, "meeting_reflow")


def test_strict_project_placeholders_only():
    code = _new_project("strict")
    c = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    try:
        m = _open(c, code)
        r = c.post(f"/api/projects/{code}/meetings/{m['id']}/notes", json={"text": "张经理同意加一次汇报"})
        assert r.status_code == 422, r.text
        ok = _note(c, code, m["id"], "【客户负责人】同意加一次汇报")
        _tag(c, code, m["id"], ok["id"], tags=["decision"], as_change=True)
        item = next(i for i in m["items"] if i["category"] == "A")
        with SessionLocal() as db:                     # 早于本规则写进来的非占位符条目：打标与提交都拒
            row = db.get(MeetingItem, item["id"])
            row.result, row.value = "change", "张经理负责范围"
            db.commit()
        _tag(c, code, m["id"], item["id"], 422, tags=["opinion"])
        assert c.post(f"/api/projects/{code}/meetings/{m['id']}/reflow/commit").status_code == 200
    finally:
        c.__exit__(None, None, None)


def test_non_member_404(proj):
    code, member, _, _ = proj
    m = _open(member, code)
    n = _note(member, code, m["id"], "会上记录一条")
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    try:
        base = f"/api/projects/{code}/meetings/{m['id']}"
        assert outsider.get(f"{base}/reflow").status_code == 404
        assert outsider.post(f"{base}/reflow/commit").status_code == 404
        assert outsider.post(f"{base}/items/{n['id']}/tag", json={"tags": ["risk"]}).status_code == 404
        assert outsider.post(f"{base}/items/{n['id']}/done").status_code == 404
    finally:
        outsider.__exit__(None, None, None)


def test_frontend_contract_a228(proj):
    """A228 会议页（已合并）的约定：标签、去向按中文名收发；速记带标签；只改记为变更不清标签；
    预览给 rows / submitted_at；提交可带每行改过的去向；会议带 reflow_at。"""
    code, member, _, _ = proj
    m = _open(member, code)
    mid = m["id"]
    r = member.post(f"/api/projects/{code}/meetings/{mid}/notes", json={"text": "客户要求周报改双周", "tags": ["客户意见"]})
    assert r.status_code == 201, r.text
    op = r.json()
    assert op["tags"] == ["客户意见"] and op["tag_keys"] == ["opinion"]
    risk = _note(member, code, mid, "机房搬迁窗口紧")
    out = _tag(member, code, mid, risk["id"], tags=["风险"])
    assert out["tags"] == ["风险"] and out["dest"] == ""
    out = _tag(member, code, mid, risk["id"], as_change=True)          # 只带 as_change：标签保留
    assert out["tags"] == ["风险"] and out["as_change"]
    item = _note(member, code, mid, "接口人变更要同步风险")
    _tag(member, code, mid, item["id"], tags=["决定"], dest="项目全景", dest_ref="risks.risks")

    pv = member.get(f"/api/projects/{code}/meetings/{mid}/reflow").json()
    rows = {r["id"]: r for r in pv["rows"]}
    assert rows[op["id"]]["dest"] == "项目口径" and rows[op["id"]]["tags"] == ["客户意见"]
    assert rows[op["id"]]["text"] == "客户要求周报改双周" and rows[op["id"]]["category"] == ""
    assert rows[risk["id"]]["disp"] == "记为变更" and rows[item["id"]]["dest"] == "项目全景"
    assert pv["submitted_at"] == ""

    r = member.post(f"/api/projects/{code}/meetings/{mid}/reflow/commit",
                    json={"rows": [{"id": op["id"], "dest": "只记入纪要"}, {"id": risk["id"], "dest": "变更登记册"}]})
    assert r.status_code == 200, r.text
    assert r.json()["submitted_at"]
    pid = _pid(code)
    with SessionLocal() as db:
        assert db.scalar(select(ProjectTerm).where(ProjectTerm.project_id == pid,
                                                   ProjectTerm.name == "客户要求周报改双周")) is None
        assert db.scalar(select(ChangeOrder).where(ChangeOrder.project_id == pid,
                                                   ChangeOrder.request == "机房搬迁窗口紧")) is not None
    assert member.get(f"/api/projects/{code}/meetings/{mid}").json()["reflow_at"]
    assert member.post(f"/api/projects/{code}/meetings/{mid}/reflow/commit",
                       json={"rows": [{"id": op["id"], "dest": "不存在"}]}).status_code == 409


def test_commit_rows_unknown_dest_rejected(proj):
    code, member, _, _ = proj
    m = _open(member, code)
    n = _note(member, code, m["id"], "需要补一份清单")
    _tag(member, code, m["id"], n["id"], tags=["行动项"])
    r = member.post(f"/api/projects/{code}/meetings/{m['id']}/reflow/commit",
                    json={"rows": [{"id": n["id"], "dest": "不存在"}]})
    assert r.status_code == 422
    with SessionLocal() as db:
        assert db.get(Meeting, m["id"]).reflowed_at is None
