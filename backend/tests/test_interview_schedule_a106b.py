"""六期 A106 续：访谈日程接 A103 启动会回流、保存拖动记 B73 候选、发客户接口人确认、确认后回填主计划、Word 导出。

虚拟客户数据；项目用 test_deliverables._new_project 现建，启动会回流按 test_meetings_a103 的点选方式确认。"""
import io

from docx import Document
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, InterviewSchedule, Project
from app.project import interview_plan as ip

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project
from .test_meetings_a103 import _mark, _mark_rest, _open


def test_parse_meeting_values():
    assert ip.parse_dates("2027-03-08 至 2027/3/19") == ["2027-03-08", "2027-03-19"]
    assert ip.parse_dates("2027年3月5日") == ["2027-03-05"]
    assert ip.parse_ranges("2027-03-10～2027-03-11；2027-03-15") == [
        {"start": "2027-03-10", "end": "2027-03-11"}, {"start": "2027-03-15", "end": "2027-03-15"}]
    people, unparsed = ip.parse_people("李总（安全负责人）、张工(IT运维)\n运营值班：王工 赵工\n待定的人")
    assert people == [{"name": "李总", "role": "安全负责人"}, {"name": "张工", "role": "IT运维"},
                      {"name": "王工", "role": "运营值班"}, {"name": "赵工", "role": "运营值班"}]
    assert unparsed == ["待定的人"]


def test_diff_counts_for_b73():
    auto = [{"name": "甲", "role": "r", "date": "2027-03-08", "start": "09:00", "end": "10:00"},
            {"name": "乙", "role": "r", "date": "2027-03-08", "start": "10:15", "end": "11:15"}]
    edited = [{**auto[0], "start": "14:00", "end": "15:00"},
              {"name": "丙", "role": "r", "date": "2027-03-09", "start": "09:00", "end": "10:00"}]
    assert ip.diff_counts(auto, edited) == {"moved": 1, "added": 1, "removed": 1}
    assert ip.diff_counts(auto, auto) == {"moved": 0, "added": 0, "removed": 0}


def _kickoff(code: str, member, pm) -> None:
    m = _open(member, code)
    _mark(member, code, m, "onsite_window", "change", "2027-03-08 至 2027-03-12")
    _mark(member, code, m, "blackout", "change", "2027-03-09")
    _mark(member, code, m, "interviewees", "change", "虚拟甲（安全负责人）、虚拟乙（IT运维）")
    _mark_rest(member, code, m)
    r = pm.post(f"/api/projects/{code}/meetings/{m['id']}/confirm")
    assert r.status_code == 200, r.text


def test_full_flow_inputs_save_send_confirm_export():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    base = f"/api/projects/{code}/survey/interview-plan"
    assert member.get(f"{base}/inputs").json()["meeting_id"] is None     # 还没有启动会回流
    _kickoff(code, member, pm)

    inp = member.get(f"{base}/inputs").json()
    assert inp["window"] == {"start": "2027-03-08", "end": "2027-03-12"}
    assert inp["blackout"] == [{"start": "2027-03-09", "end": "2027-03-09"}]
    assert [p["name"] for p in inp["people"]] == ["虚拟甲", "虚拟乙"]
    auto = member.post(f"{base}/schedule", json={k: inp[k] for k in ("people", "window", "blackout")}).json()
    assert all(s["date"] != "2027-03-09" for s in auto["sessions"])     # 避开回流的不可用时段

    assert member.get(f"{base}/saved").json() is None
    assert member.post(f"{base}/saved/send").status_code == 409            # 没保存不能发
    moved = [dict(auto["sessions"][0], date="2027-03-10")] + auto["sessions"][1:]
    r = member.put(f"{base}/saved", json={"sessions": moved, "auto": auto["sessions"]})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "draft" and r.json()["changes"] == {"moved": 1, "added": 0, "removed": 0}
    bad = member.put(f"{base}/saved", json={"sessions": [dict(moved[0], start="11:00", end="10:00")]})
    assert bad.status_code == 422

    assert member.post(f"{base}/saved/confirm", json={}).status_code == 409   # 没发不能确认
    assert member.post(f"{base}/saved/send").json()["status"] == "sent"
    assert member.get(f"{base}/plan-entries").json()["entries"] == []        # 未确认不回填
    r = member.post(f"{base}/saved/confirm", json={})
    assert r.status_code == 200 and r.json()["status"] == "confirmed"
    entries = member.get(f"{base}/plan-entries").json()["entries"]
    assert len(entries) == 2 and entries[0]["title"].startswith("访谈：")

    # 确认后再改：回到草稿，要重新发客户确认
    again = member.put(f"{base}/saved", json={"sessions": moved[:1]}).json()
    assert again["status"] == "draft" and again["changes"]["removed"] == 1   # 仍对比自动排基线

    doc = member.get(f"{base}/export")
    assert doc.status_code == 200, doc.text
    text = "\n".join(p.text for p in Document(io.BytesIO(doc.content)).paragraphs)
    assert "访谈日程" in text and "访谈提纲" in text and "安全负责人" in text

    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action.like("survey.interview_%"))).all()
        assert {"survey.interview_save", "survey.interview_send", "survey.interview_confirm",
                "survey.interview_export"} <= {lg.action for lg in logs}
        assert all("虚拟甲" not in str(lg.detail) for lg in logs)              # 审计不记姓名
        save = next(lg for lg in logs if lg.action == "survey.interview_save")
        assert '"b73_candidate": true' in save.detail
        pid = db.scalar(select(Project.id).where(Project.code == code))
        assert db.scalar(select(InterviewSchedule).where(InterviewSchedule.project_id == pid))
        assert ip.delete_for_project(db, pid) == 1


def test_non_member_404():
    other = logged_in_client(app, create_user(("consultant",), {}))
    base = "/api/projects/BANK-A/survey/interview-plan"
    for m, u in (("get", "inputs"), ("get", "saved"), ("post", "saved/send"), ("get", "plan-entries"),
                 ("get", "export"), ("get", "saved/download")):
        assert getattr(other, m)(f"{base}/{u}").status_code == 404
    assert other.put(f"{base}/saved", json={"sessions": []}).status_code == 404
    assert other.post(f"{base}/saved/confirm", json={}).status_code == 404


def test_download_schedule_for_client_registers_export_issue_1825():
    """issue 1825（总成 5.13.2）：日程“导出给客户确认”= 下载 + 外发登记；只含时间、部门、议题、参与角色，不含姓名。"""
    from app.kb.parse import _xlsx

    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pm = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    base = f"/api/projects/{code}/survey/interview-plan"
    assert member.get(f"{base}/saved/download").status_code == 409            # 没保存不能下载
    _kickoff(code, member, pm)
    inp = member.get(f"{base}/inputs").json()
    auto = member.post(f"{base}/schedule", json={k: inp[k] for k in ("people", "window", "blackout")}).json()
    assert member.put(f"{base}/saved", json={"sessions": auto["sessions"], "auto": auto["sessions"]}).status_code == 200

    doc = member.get(f"{base}/saved/download")
    assert doc.status_code == 200, doc.text
    assert doc.headers["X-Export-Version"] == "1" and doc.headers["X-Export-Id"]
    d = Document(io.BytesIO(doc.content))
    cells = [c.text for t in d.tables for r in t.rows for c in r.cells]
    text = "\n".join([p.text for p in d.paragraphs] + cells)
    assert {"日期", "时间", "部门", "议题", "参与角色"} <= set(cells)
    assert "安全负责人" in text and "虚拟甲" not in text and "虚拟乙" not in text   # 不含姓名
    assert "访谈提纲" not in text                                                  # 不带提纲题面

    x = member.get(f"{base}/saved/download?fmt=xlsx")
    assert x.status_code == 200 and x.headers["X-Export-Version"] == "2"
    sheet = str(_xlsx(x.content).sections)
    assert "日期 | 时间 | 部门 | 议题 | 参与角色" in sheet and "安全负责人" in sheet
    assert "虚拟甲" not in sheet
    assert member.get(f"{base}/saved/download?fmt=pdf").status_code == 422

    led = member.get(f"/api/projects/{code}/client-files").json()
    mine = [e for e in led["exports"] if e["kind"] == "schedule"]
    assert [e["version"] for e in mine] == [2, 1] and mine[0]["name"] == "日程确认稿"
    assert {e["ref"] for e in mine} == {"1"}                                       # ref = 日程版本，页面按它显示“vN 已导出”
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code)).all()
        assert all("虚拟甲" not in str(lg.detail) and "安全负责人" not in str(lg.detail) for lg in logs)
        dl = [lg for lg in logs if lg.action == "survey.interview_download"]
        assert len(dl) == 2 and '"sha256"' in dl[0].detail and '"size"' in dl[0].detail


def test_download_schedule_blocked_by_guard_issue_1825(monkeypatch):
    from app.services import guard

    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    base = f"/api/projects/{code}/survey/interview-plan"
    s = [{"name": "虚拟丙", "role": "运维岗", "date": "2027-03-08", "start": "09:00", "end": "10:00"}]
    assert member.put(f"{base}/saved", json={"sessions": s}).status_code == 200
    monkeypatch.setattr(ip.guard, "check", lambda t: guard.GuardResult(True, []))
    r = member.get(f"{base}/saved/download")
    assert r.status_code == 422 and "机密" in r.json()["detail"]
    assert member.get(f"/api/projects/{code}/client-files").json()["exports"] == []


def test_last_export_snapshot_for_change_notice_issue_2433():
    """issue 2433：下载给客户确认时存本次导出的版本与场次，saved 返回 last_export 供“上次已导出 → 当前”改期通知；没导出过为 null。"""
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    base = f"/api/projects/{code}/survey/interview-plan"
    s1 = [{"name": "虚拟丙", "role": "运维岗", "date": "2027-03-08", "start": "09:00", "end": "10:00"},
          {"name": "虚拟丁", "role": "安全岗", "date": "2027-03-08", "start": "10:00", "end": "11:00"}]
    assert member.put(f"{base}/saved", json={"sessions": s1}).status_code == 200
    assert member.get(f"{base}/saved").json()["last_export"] is None
    assert member.get(f"{base}/saved/download").status_code == 200
    got = member.get(f"{base}/saved").json()
    assert got["last_export"] == {"rev": 1, "sessions": s1}

    s2 = [dict(s1[0], date="2027-03-09"), {"name": "虚拟戊", "role": "开发岗", "date": "2027-03-10", "start": "14:00", "end": "15:00"}]
    assert member.put(f"{base}/saved", json={"sessions": s2, "base_rev": 1}).status_code == 200
    got = member.get(f"{base}/saved").json()
    assert got["rev"] == 2 and got["last_export"] == {"rev": 1, "sessions": s1}     # 改了没导出，仍是上次外发版本
    assert member.get(f"{base}/saved/download?fmt=xlsx").status_code == 200
    assert member.get(f"{base}/saved").json()["last_export"]["rev"] == 2
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code)).all()
        assert all("虚拟丙" not in str(lg.detail) for lg in logs)
