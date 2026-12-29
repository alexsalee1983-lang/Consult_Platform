"""六期 A217（issue #1504）：驾驶舱 › 进度泳道 › 调整计划四步向导。

两方案用 A208 的 delay_plan.compute；超合同自动登记变更并出客户确认文本；确认后会议、台账承诺日、客户侧任务级联，
已逾期台账保留；重复确认幂等；非项目成员 404；审计不记原文。虚拟客户数据，项目用 test_deliverables._new_project 现建。
"""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ChangeOrder, ClientMeetingPlan, ClientSideTask, MaterialReceipt, PlanVersion, Project
from app.project import materials

from .conftest import create_user, logged_in_client
from .test_contract_a40 import _card, _store
from .test_deliverables import _new_project

MILESTONES = "启动：第 1～2 周 启动会；调研：第 3～5 周 现场调研；分析：第 6～8 周 中期汇报；验收：第 9～12 周 验收签回"
PERIOD = "2027-01-04 至 2027-03-29"
BODY = {"reason": "client", "origin": "2027-02-01", "days": 5}


@pytest.fixture()
def proj():
    code = _new_project()
    _store(code, _card(period=PERIOD, milestones=MILESTONES))
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    return code, member, pm


def _pid(db, code: str) -> int:
    return db.scalar(select(Project.id).where(Project.code == code))


def _seed(code: str) -> tuple[str, str, int]:
    """资料台账：一项 2027-02-10 到期（随段顺延）、一项已逾期（保留）；客户侧任务一件 2027-02-15 周。"""
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        its = materials.items(p)
        assert len(its) >= 2
        a, b = its[0].code, its[1].code
        today = clock.today()
        db.add(MaterialReceipt(project_id=p.id, item_code=a, status="missing", due_on=date(2027, 2, 10)))
        db.add(MaterialReceipt(project_id=p.id, item_code=b, status="missing", due_on=today - timedelta(days=5)))
        t = ClientSideTask(project_id=p.id, dept="信息科技部", week=date(2027, 2, 15), hours=2, label="资料补交",
                           kind="other", created_by="t")
        db.add(t)
        db.commit()
        return a, b, t.id


def test_state_has_baseline_and_warning(proj):
    code, member, _ = proj
    _seed(code)
    r = member.get(f"/api/projects/{code}/plan/adjust")
    assert r.status_code == 200, r.text
    b = r.json()
    assert [s["name"] for s in b["baseline"]] == ["启动", "调研", "分析", "验收"]
    cut = [{k: s[k] for k in ("key", "name", "start", "end")} for s in b["current"]]
    assert cut == b["baseline"] and b["can_edit"] is False
    assert b["warning"]["reason"] == "client" and "可能延期" in b["warning"]["text"]
    assert set(b["reasons"].values()) == {"客户原因", "我方原因", "范围变化", "不可抗力"}


def test_preview_two_plans_and_impact(proj):
    code, member, _ = proj
    _seed(code)
    r = member.post(f"/api/projects/{code}/plan/adjust/preview", json=BODY)
    assert r.status_code == 200, r.text
    b = r.json()
    post, comp = b["plans"]["postpone"], b["plans"]["compress"]
    assert post["label"] == "整体顺延" and comp["label"] == "压缩后续"
    assert post["impact"]["over_contract"] is True and comp["impact"]["over_contract"] is False
    assert b["recommend"] == "compress"
    assert post["impact"]["meetings"] == 1 and post["impact"]["ledger"] == 1 and post["impact"]["tasks"] == 1
    assert post["impact"]["acceptance_moved"] is True
    assert [x["overdue_days"] for x in b["overdue_kept"]] == [5]
    for bad in ({**BODY, "reason": "weather"}, {**BODY, "days": 0}, {**BODY, "days": 61}):
        assert member.post(f"/api/projects/{code}/plan/adjust/preview", json=bad).status_code == 422
    assert "人日" not in r.text and "工时" not in r.text


def test_confirm_within_contract_cascades_and_idempotent(proj):
    code, member, pm = proj
    a, b, tid = _seed(code)
    body = {**BODY, "choice": "compress"}
    assert member.post(f"/api/projects/{code}/plan/adjust/confirm", json=body).status_code == 403
    r = pm.post(f"/api/projects/{code}/plan/adjust/confirm", json=body)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["repeat"] is False and v["version"]["version"] == 2 and v["version"]["change_order"] is None
    assert v["client_text"] == ""
    assert all("原通知作废" in n for n in v["notices"])
    with SessionLocal() as db:
        pid = _pid(db, code)
        recs = {x.item_code: x for x in db.scalars(select(MaterialReceipt).where(MaterialReceipt.project_id == pid))}
        assert recs[a].due_on == date(2027, 2, 17)                     # 2-10 顺延 5 个工作日
        assert recs[b].due_on == clock.today() - timedelta(days=5)      # 已逾期保留
        assert db.get(ClientSideTask, tid).week == date(2027, 2, 15)   # 段被压缩后仍落在原周
        assert db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == pid)).first() is None
    s = member.get(f"/api/projects/{code}/plan/adjust").json()
    assert s["version"] == 2 and s["current"] != s["baseline"]
    assert s["current"][-1]["end"] <= s["baseline"][-1]["end"]          # 压缩后续：保住完成日
    again = pm.post(f"/api/projects/{code}/plan/adjust/confirm", json=body).json()
    assert again["repeat"] is True and again["version"]["version"] == 2
    with SessionLocal() as db:
        assert len(db.scalars(select(PlanVersion).where(PlanVersion.project_id == _pid(db, code))).all()) == 1


def test_confirm_over_contract_registers_change(proj):
    code, _, pm = proj
    _seed(code)
    r = pm.post(f"/api/projects/{code}/plan/adjust/confirm", json={**BODY, "choice": "postpone"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["version"]["over_contract"] is True and v["version"]["change_order"]
    assert "客户确认" in v["client_text"] and "超出合同工期" in v["client_text"]
    assert v["notices"] and "中期汇报" in v["notices"][0]
    with SessionLocal() as db:
        co = db.get(ChangeOrder, v["version"]["change_order"]["id"])
        assert co.kind == "time" and co.status == "draft" and co.origin == "调整计划 v2"
        pid = _pid(db, code)
        m = db.scalars(select(ClientMeetingPlan).where(ClientMeetingPlan.project_id == pid,
                                                       ClientMeetingPlan.name == "中期汇报")).one()
        assert m.on_date == date(2027, 3, 5)                           # 02-28（周日）顺延 5 个工作日
        logs = db.scalars(select(AuditLog).where(AuditLog.action == "plan.adjust",
                                                 AuditLog.project_code == code)).all()
        assert len(logs) == 1 and logs[0].result == "allowed"
        detail = str(logs[0].detail)
        assert "postpone" in detail and "中期汇报" not in detail and "客户确认" not in detail


def test_non_member_404(proj):
    code, _, _ = proj
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    assert outsider.get(f"/api/projects/{code}/plan/adjust").status_code == 404
    assert outsider.post(f"/api/projects/{code}/plan/adjust/preview", json=BODY).status_code == 404
    assert outsider.post(f"/api/projects/{code}/plan/adjust/confirm",
                         json={**BODY, "choice": "postpone"}).status_code == 404
