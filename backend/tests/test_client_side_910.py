"""issue 1372（#910 子单）：客户侧安排按部门 × 周的小时、Agent 调整建议一键采纳、会前预读说明；对外格式存储字段。"""
from datetime import date, timedelta

from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.models import AuditLog, InterviewSchedule, Project

from .test_requirements_a73 import _clients


def _pid(code: str) -> int:
    with SessionLocal() as db:
        return db.scalar(select(Project.id).where(Project.code == code))


def _mon(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _sched(code: str, rows: list[tuple[str, date, str, str]]) -> None:
    s = [{"name": f"访谈{i}", "role": r, "date": d.isoformat(), "start": a, "end": b} for i, (r, d, a, b) in enumerate(rows)]
    with SessionLocal() as db:
        db.add(InterviewSchedule(project_id=_pid(code), auto=[], sessions=s, status="confirmed"))
        db.commit()


def _cell(body: dict, dept: str, week: date) -> dict:
    row = next(r for r in body["depts"]["rows"] if r["dept"] == dept)
    return row["cells"][body["depts"]["weeks"].index(week.isoformat())]


def test_dept_week_hours_from_interviews_and_tasks_and_overload():
    code, member, pm = _clients()
    mon = _mon(clock.today())
    nxt = mon + timedelta(days=7)
    _sched(code, [("科技部", nxt, "09:00", "11:00"), ("风险部", nxt, "09:00", "10:00")])
    assert member.post(f"/api/projects/{code}/client-schedule/tasks",
                       json={"dept": "科技部", "week": nxt.isoformat(), "hours": 2, "label": "资料补交 2 份",
                             "kind": "material"}).status_code == 403          # 非项目经理不能加
    r = pm.post(f"/api/projects/{code}/client-schedule/tasks",
                json={"dept": "科技部", "week": nxt.isoformat(), "hours": 3, "label": "待确认 3 条", "kind": "confirm"})
    assert r.status_code == 201, r.text
    b = member.get(f"/api/projects/{code}/client-schedule").json()
    assert b["limit"] == 4 and "weeks" in b and "rows" in b          # 老字段（角色 × 场次）保留
    c = _cell(b, "科技部", nxt)
    assert c["hours"] == 5 and c["over"] is True
    assert {i["label"] for i in c["items"]} == {"访谈", "待确认 3 条"}
    assert _cell(b, "风险部", nxt)["over"] is False
    # 未超的周给出空格（0 小时）
    assert _cell(b, "风险部", nxt)["hours"] == 1


def test_suggestion_moves_movable_task_and_adopt():
    code, member, pm = _clients()
    mon = _mon(clock.today())
    nxt = mon + timedelta(days=7)
    _sched(code, [("科技部", nxt, "09:00", "12:00")])                 # 访谈不可挪
    tid = pm.post(f"/api/projects/{code}/client-schedule/tasks",
                  json={"dept": "科技部", "week": nxt.isoformat(), "hours": 2, "label": "资料补交 2 份",
                        "kind": "material"}).json()["id"]
    b = member.get(f"/api/projects/{code}/client-schedule").json()
    sug = b["suggestions"]
    assert len(sug) == 1 and sug[0]["task_id"] == tid and sug[0]["to_week"] == mon.isoformat()
    assert "科技部" in sug[0]["text"] and "4 小时" in sug[0]["text"]
    body = {"task_id": tid, "week": sug[0]["to_week"]}
    assert member.post(f"/api/projects/{code}/client-schedule/adopt", json=body).status_code == 403
    bad = pm.post(f"/api/projects/{code}/client-schedule/adopt", json={"task_id": tid, "week": nxt.isoformat()})
    assert bad.status_code == 409                                       # 不是当前建议的不收
    after = pm.post(f"/api/projects/{code}/client-schedule/adopt", json=body).json()
    assert after["suggestions"] == []
    assert _cell(after, "科技部", nxt)["hours"] == 3 and _cell(after, "科技部", mon)["hours"] == 2
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "plan.client_adopt")).all()[-1]
        assert a.project_code == code and "资料补交" not in str(a.detail)


def test_task_delete_and_limit_and_guard():
    code, member, pm = _clients()
    nxt = _mon(clock.today()) + timedelta(days=7)
    tid = pm.post(f"/api/projects/{code}/client-schedule/tasks",
                  json={"dept": "合规部", "week": nxt.isoformat(), "hours": 3, "label": "制度清单核对",
                        "kind": "review"}).json()["id"]
    assert pm.post(f"/api/projects/{code}/client-schedule/limit", json={"hours": 2}).json()["limit"] == 2
    b = member.get(f"/api/projects/{code}/client-schedule").json()
    assert _cell(b, "合规部", nxt)["over"] is True
    assert pm.delete(f"/api/projects/{code}/client-schedule/tasks/{tid}").status_code == 204
    assert member.get(f"/api/projects/{code}/client-schedule").json()["depts"]["rows"] == []
    leak = pm.post(f"/api/projects/{code}/client-schedule/tasks",
                   json={"dept": "科技部", "week": nxt.isoformat(), "hours": 1, "kind": "other",
                         "label": "password=Abc123!@#"})
    assert leak.status_code == 422
    assert pm.post(f"/api/projects/{code}/client-schedule/tasks",
                   json={"dept": "科技部", "week": nxt.isoformat(), "hours": 1, "kind": "xx", "label": "x"}
                   ).status_code == 422


def test_prereads_by_meeting_and_add_hours():
    code, member, pm = _clients()
    nxt = _mon(clock.today()) + timedelta(days=7)
    meet = (nxt + timedelta(days=2)).isoformat()
    assert pm.post(f"/api/projects/{code}/client-meetings", json={"name": "专题会", "date": meet, "reason": "加一场专题会"}).status_code == 201
    _sched(code, [("科技部", nxt, "09:00", "10:00")])
    b = member.get(f"/api/projects/{code}/client-schedule").json()
    m = next(x for x in b["prereads"] if x["meeting"] == "专题会")
    assert m["date"] == meet
    assert any(r["dept"] == "科技部" and r["draft"] for r in m["rows"])   # 按部门自动生成草稿行
    body = {"meeting": "专题会", "dept": "科技部", "material": "报告第 3、4 章（18 页）", "minutes": 60,
            "decision": "确认 4.3 出境数据口径；签关口②", "attendees": "对接人必到"}
    assert member.put(f"/api/projects/{code}/client-schedule/prereads", json=body).status_code == 403
    r = pm.put(f"/api/projects/{code}/client-schedule/prereads", json=body)
    assert r.status_code == 200, r.text
    m = next(x for x in r.json()["prereads"] if x["meeting"] == "专题会")
    row = next(x for x in m["rows"] if x["dept"] == "科技部")
    assert row["draft"] is False and row["material"].startswith("报告") and row["minutes"] == 60
    c = _cell(r.json(), "科技部", nxt)
    assert c["hours"] == 2 and any(i["label"] == "预读 · 专题会" for i in c["items"])
    assert pm.put(f"/api/projects/{code}/client-schedule/prereads",
                  json={**body, "meeting": "不存在的会"}).status_code == 404


def test_client_format_fields_and_cover():
    code, member, pm = _clients()
    g = member.get(f"/api/projects/{code}/client-template").json()
    assert g["format"] == {"language": "中文", "co_sign": "", "term_map": [], "updated_by": "", "updated_at": None}
    assert g["cover"]["client"] == code and g["cover"]["language"] == "中文" and g["cover"]["level"]
    body = {"language": "中英双语", "co_sign": "联合署名单位（虚拟）",
            "term_map": [{"ours": "数据出境", "theirs": "跨境传输"}, {"ours": "不合规", "theirs": "差距"}]}
    assert member.put(f"/api/projects/{code}/client-template/format", json=body).status_code == 403
    r = pm.put(f"/api/projects/{code}/client-template/format", json=body)
    assert r.status_code == 200, r.text
    g = member.get(f"/api/projects/{code}/client-template").json()
    assert g["format"]["language"] == "中英双语" and len(g["format"]["term_map"]) == 2
    assert g["cover"]["co_sign"] == "联合署名单位（虚拟）" and g["cover"]["language"] == "中英双语"
    assert pm.put(f"/api/projects/{code}/client-template/format",
                  json={**body, "language": "法文"}).status_code == 422
    assert pm.put(f"/api/projects/{code}/client-template/format",
                  json={**body, "term_map": [{"ours": "", "theirs": "x"}]}).status_code == 422
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "template.client.format")).all()[-1]
        assert "跨境传输" not in str(a.detail)


def test_non_member_404():
    code, _, _ = _clients()
    from app.main import app

    from .conftest import create_user, logged_in_client
    out = logged_in_client(app, create_user(("consultant",), {}))
    assert out.get(f"/api/projects/{code}/client-schedule").status_code == 404
    assert out.put(f"/api/projects/{code}/client-template/format", json={"language": "中文"}).status_code == 404
