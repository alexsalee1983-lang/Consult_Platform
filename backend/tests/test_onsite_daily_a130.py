"""六期 A130：驻场日报与会后离线确认表（app/project/onsite_daily.py）。

日报：场次今日 / 累计、按日累计线与结论、新增资料与冲突、明天只写角色不写姓名、待确认项；
离线确认表：只含已确认会议里仍待定的项，A107 版式导出（记审计）→ 客户回填导回给逐项建议（不落库）→
逐项应用经追加更正，应用后不再出现；严格档建议值用占位符、不收回填原文；机密级整份拒收；非成员 404。虚拟客户数据。"""
import secrets
from datetime import date, datetime

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Evidence, InterviewSchedule, Meeting, MeetingEvent, MeetingItem, Project
from app.project import client_excel as ce
from app.project import onsite_daily as od
from app.project.selfeval import read_sheets

from .conftest import create_user, logged_in_client
from .test_client_excel import _resave

DAY = "2027-03-09"
SUGGEST = "分管副行长（虚拟）"
SECRET = "管理员口令 password=Xy9#kLm2Qw7"


def _project(tier: str = "standard") -> str:
    code = f"BANK-A-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        db.add(Project(code=code, service="SOC 运营体系设计", industry="银行", tier=tier))
        db.commit()
    return code


def _client(code: str):
    return logged_in_client(app, create_user(("consultant",), {code: "member"}))


def _pid(db, code: str) -> int:
    return db.scalar(select(Project.id).where(Project.code == code))


def _meeting(code: str, status: str = "confirmed") -> tuple[int, list[int]]:
    """启动会：两项会上待定（会后确认）、一项会上已确认。"""
    with SessionLocal() as db:
        m = Meeting(project_id=_pid(db, code), kind="kickoff", status=status, created_by="t")
        db.add(m)
        db.flush()
        rows = [MeetingItem(meeting_id=m.id, category="C", key="report_to", label="高层汇报对象", suggested=SUGGEST,
                            result="pending"),
                MeetingItem(meeting_id=m.id, category="D", key="interviewees", label="受访人名单", suggested="14 人",
                            result="pending"),
                MeetingItem(meeting_id=m.id, category="A", key="scope_org", label="组织范围", suggested="总行",
                            result="confirm")]
        db.add_all(rows)
        db.commit()
        return m.id, [r.id for r in rows]


def _onsite_data(code: str) -> None:
    sessions = [{"name": "张三（虚拟）", "role": r, "date": d, "start": s, "end": e} for r, d, s, e in (
        ("安全负责人", "2027-03-08", "09:30", "10:30"), ("运维主管", "2027-03-08", "14:00", "15:00"),
        ("风险部负责人", "2027-03-09", "09:30", "10:30"), ("数据库管理岗", "2027-03-09", "11:00", "12:00"),
        ("审计岗", "2027-03-10", "09:30", "10:30"))]
    with SessionLocal() as db:
        pid = _pid(db, code)
        db.add(InterviewSchedule(project_id=pid, auto=sessions, sessions=sessions, status="confirmed"))
        for n, (role, d) in enumerate((("安全负责人", "2027-03-08"), ("运维主管", "2027-03-08"), ("风险部负责人", DAY)), 1):
            db.add(Evidence(project_id=pid, code=f"I-{n:02d}", kind="interview", seq=n, title="现场访谈纪要（内部）",
                            interviewee_role=role, occurred_on=date.fromisoformat(d), created_by="t"))
        for n, d in enumerate(("2027-03-08", DAY, DAY), 1):
            db.add(Evidence(project_id=pid, code=f"D-{n:02d}", kind="document", seq=n, title="制度（虚拟）",
                            created_by="t", created_at=datetime.fromisoformat(d + "T08:00:00+00:00")))
        m = Meeting(project_id=pid, kind="onsite", status="confirmed", created_by="t")
        db.add(m)
        db.flush()
        it = MeetingItem(meeting_id=m.id, category="H", key="q1", label="题", result="no")
        db.add(it)
        db.flush()
        db.add(MeetingEvent(project_id=pid, meeting_id=m.id, item_id=it.id, target="issues",
                            created_at=datetime.fromisoformat(DAY + "T08:00:00+00:00")))
        db.commit()


def test_series_and_conclusion_pure():
    s = [{"date": "2027-03-08"}, {"date": "2027-03-08"}, {"date": "2027-03-09"}]
    out = od.series(s, [date(2027, 3, 8)])
    assert out == [{"date": "2027-03-08", "planned": 2, "done": 1}, {"date": "2027-03-09", "planned": 3, "done": 1}]
    assert "落后 1 场" in od.conclusion(2, 1, 3)
    assert "按计划" in od.conclusion(2, 2, 3) and "全部完成" in od.conclusion(3, 3, 3)
    assert "访谈日程" in od.conclusion(0, 0, 0)
    assert od.proposal("确认", "", False) == "confirm"
    assert od.proposal("按备注修改", "15 人", False) == "follow"
    assert od.proposal("按备注修改", "15 人", True) == "pending"       # 严格档不收回填
    assert od.proposal("按备注修改", "", False) == "pending" and od.proposal("", "x", False) == "pending"


def test_daily_counts_tomorrow_roles_only_and_pending_confirm():
    code = _project()
    _onsite_data(code)
    _meeting(code)
    _meeting(code, status="open")                    # 未确认的会不进离线确认表
    c = _client(code)
    r = c.get(f"/api/projects/{code}/onsite/daily", params={"day": DAY})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["weekday"] == "周二" and d["prev"] == "2027-03-08" and d["next"] == "2027-03-10"
    assert d["interviews"] == {"today_done": 1, "today_total": 2, "done": 3, "planned": 4, "total": 5}
    assert [x["planned"] for x in d["series"]] == [2, 4, 5] and [x["done"] for x in d["series"]] == [2, 3, 3]
    assert "落后 1 场" in d["conclusion"]
    assert d["materials"] == {"today": 2, "total": 3}
    assert d["conflicts"] == {"today": 1, "total": 1}
    assert d["tomorrow"]["date"] == "2027-03-10" and d["tomorrow"]["sessions"][0]["role"] == "审计岗"
    assert "张三" not in r.text                         # 只写角色不写姓名
    assert d["pending_confirm"]["count"] == 2 and d["pending_confirm"]["meetings"][0]["kind_name"] == "启动会"
    assert c.get(f"/api/projects/{code}/onsite/daily", params={"day": "x"}).status_code == 422
    assert c.get(f"/api/projects/{code}/onsite/daily").status_code == 200


def _fill(data: bytes, answers: dict[str, tuple[str, str]]) -> bytes:
    edited = []
    for name, rows in read_sheets(data):
        rows = [list(x) for x in rows]
        for row in rows[ce.FIRST_ROW:]:
            row += [""] * (7 - len(row))
            if row[0] in answers:
                row[ce.ANS_COL], row[ce.NOTE_COL] = answers[row[0]]
        edited.append((name, rows))
    return _resave(edited)


def test_offline_export_import_apply_roundtrip():
    code = _project()
    mid, (a, b, done) = _meeting(code)
    c = _client(code)
    v = c.get(f"/api/projects/{code}/meetings/{mid}/offline").json()
    assert [x["id"] for x in v["items"]] == [a, b] and v["items"][0]["suggested"] == SUGGEST
    assert v["items"][0]["impact"] == "通讯录、催收计划" and v["items"][1]["ref"] == "D1"   # D1：调研第 1 项
    r = c.get(f"/api/projects/{code}/meetings/{mid}/offline.xlsx")
    assert r.status_code == 200, r.text
    assert "spreadsheetml" in r.headers["content-type"]
    sheets = dict(read_sheets(r.content))
    assert sheets[ce.META][0][:4] == ["类型", "confirm", "包号", f"MT-{mid}"]
    filled = _fill(r.content, {f"C-{a}": ("按备注修改", "分管副行长，首席风险官列席"), f"C-{b}": ("确认", "")})
    r = c.post(f"/api/projects/{code}/meetings/{mid}/offline/import",
               files={"file": ("back.xlsx", filled, "application/octet-stream")})
    assert r.status_code == 200, r.text
    got = {x["item_id"]: x for x in r.json()["items"]}
    assert got[a]["proposal"] == "follow" and got[a]["note"] == "分管副行长，首席风险官列席"
    assert got[b]["proposal"] == "confirm"
    assert got[a]["impact"] == "通讯录、催收计划" and got[b]["impact"] == "主计划、催收计划"   # issue 1335 将刷新
    with SessionLocal() as db:                       # 导入不落库
        assert db.scalar(select(MeetingItem).where(MeetingItem.meeting_id == mid, MeetingItem.category == "Z")) is None

    r = c.post(f"/api/projects/{code}/meetings/{mid}/offline/apply",
               json={"decisions": [{"item_id": a, "choice": "follow", "value": got[a]["note"]},
                                   {"item_id": b, "choice": "pending"}]})
    assert r.status_code == 200, r.text
    assert r.json() == {"applied": 1, "kept": 1, "left": 1}
    left = c.get(f"/api/projects/{code}/meetings/{mid}/offline").json()["items"]
    assert [x["id"] for x in left] == [b]
    with SessionLocal() as db:
        fix = db.scalar(select(MeetingItem).where(MeetingItem.meeting_id == mid, MeetingItem.category == "Z"))
        assert fix.source == str(a) and "首席风险官列席" in fix.value
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action.like("meeting.offline%"))).all()
    assert {x.action for x in logs} == {"meeting.offline_export", "meeting.offline_import", "meeting.offline_apply"}
    assert SUGGEST not in str([x.detail for x in logs]) and "首席风险官" not in str([x.detail for x in logs])
    # 已处理、不在本场的项、按回填不写内容都拒绝
    for bad, status in (({"item_id": a, "choice": "confirm"}, 404), ({"item_id": done, "choice": "confirm"}, 404),
                        ({"item_id": b, "choice": "follow"}, 422), ({"item_id": b, "choice": "x"}, 422)):
        assert c.post(f"/api/projects/{code}/meetings/{mid}/offline/apply",
                      json={"decisions": [bad]}).status_code == status, bad


def test_offline_rejects_open_meeting_wrong_file_and_secret():
    code = _project()
    open_mid, _ = _meeting(code, status="open")
    c = _client(code)
    assert c.get(f"/api/projects/{code}/meetings/{open_mid}/offline").status_code == 409
    mid, (a, _b, _d) = _meeting(code)
    other, _ = _meeting(code)
    data = c.get(f"/api/projects/{code}/meetings/{other}/offline.xlsx").content
    r = c.post(f"/api/projects/{code}/meetings/{mid}/offline/import", files={"file": ("x.xlsx", data, "application/octet-stream")})
    assert r.status_code == 422 and "不是这场会" in r.json()["detail"]
    data = c.get(f"/api/projects/{code}/meetings/{mid}/offline.xlsx").content
    r = c.post(f"/api/projects/{code}/meetings/{mid}/offline/import",
               files={"file": ("x.xlsx", _fill(data, {f"C-{a}": ("按备注修改", SECRET)}), "application/octet-stream")})
    assert r.status_code == 422 and "Xy9#kLm2Qw7" not in r.text
    assert c.post(f"/api/projects/{code}/meetings/{mid}/offline/import").status_code == 422
    r = c.post(f"/api/projects/{code}/meetings/{mid}/offline/apply",
               json={"decisions": [{"item_id": a, "choice": "follow", "value": SECRET}]})
    assert r.status_code == 422 and "Xy9#kLm2Qw7" not in r.text


def test_strict_placeholder_and_no_client_text():
    code = _project("strict")
    mid, (a, _b, _d) = _meeting(code)
    c = _client(code)
    v = c.get(f"/api/projects/{code}/meetings/{mid}/offline").json()
    assert v["strict"] and all(x["suggested"] == "" for x in v["items"])
    data = c.get(f"/api/projects/{code}/meetings/{mid}/offline.xlsx").content
    assert SUGGEST not in str(read_sheets(data)) and "占位符" in str(read_sheets(data))
    r = c.post(f"/api/projects/{code}/meetings/{mid}/offline/import",
               files={"file": ("x.xlsx", _fill(data, {f"C-{a}": ("按备注修改", "改为 15 人")}), "application/octet-stream")})
    assert r.status_code == 200, r.text
    row = next(x for x in r.json()["items"] if x["item_id"] == a)
    assert row["note"] == "" and row["proposal"] == "pending"
    assert c.post(f"/api/projects/{code}/meetings/{mid}/offline/apply",
                  json={"decisions": [{"item_id": a, "choice": "follow", "value": "15 人"}]}).status_code == 422
    assert c.post(f"/api/projects/{code}/meetings/{mid}/offline/apply",
                  json={"decisions": [{"item_id": a, "choice": "confirm"}]}).json()["applied"] == 1


def test_non_member_404():
    code = _project()
    mid, _ = _meeting(code)
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{code}/onsite/daily").status_code == 404
    assert other.get(f"/api/projects/{code}/meetings/{mid}/offline").status_code == 404
    assert other.get(f"/api/projects/{code}/meetings/{mid}/offline.xlsx").status_code == 404
    assert other.post(f"/api/projects/{code}/meetings/{mid}/offline/apply", json={"decisions": []}).status_code == 404


def _no_suggest_item(mid: int) -> int:
    with SessionLocal() as db:
        r = MeetingItem(meeting_id=mid, category="D", key="venue", label="访谈地点", suggested="", result="pending")
        db.add(r)
        db.commit()
        return r.id


def _corrections(mid: int) -> list[MeetingItem]:
    with SessionLocal() as db:
        return list(db.scalars(select(MeetingItem).where(MeetingItem.meeting_id == mid, MeetingItem.category == "Z")))


def test_apply_rejects_duplicate_item_ids():
    """#1097-1：同一项出现两次不追加两条更正。"""
    code = _project()
    mid, (a, _b, _d) = _meeting(code)
    c = _client(code)
    r = c.post(f"/api/projects/{code}/meetings/{mid}/offline/apply",
               json={"decisions": [{"item_id": a, "choice": "confirm"}, {"item_id": a, "choice": "follow", "value": "改"}]})
    assert r.status_code == 422 and "重复" in r.json()["detail"]
    assert _corrections(mid) == []


def test_apply_prechecks_guard_before_any_write():
    """#1097-2：后面一项命中机密级检测时，前面的项也不写（不部分应用）。"""
    code = _project()
    mid, (a, b, _d) = _meeting(code)
    c = _client(code)
    r = c.post(f"/api/projects/{code}/meetings/{mid}/offline/apply",
               json={"decisions": [{"item_id": a, "choice": "confirm"}, {"item_id": b, "choice": "follow", "value": SECRET}]})
    assert r.status_code == 422 and "Xy9#kLm2Qw7" not in r.text
    assert _corrections(mid) == []
    assert len(c.get(f"/api/projects/{code}/meetings/{mid}/offline").json()["items"]) == 2


def test_no_suggestion_cannot_confirm():
    """#1097-3：会上没给建议值的项，离线表不给“确认”，导入不建议确认，应用拒绝确认。"""
    code = _project()
    mid, _rows = _meeting(code)
    n = _no_suggest_item(mid)
    with SessionLocal() as db:
        its = {it.code: it for it in od.excel_items(db.get(Project, _pid(db, code)), [db.get(MeetingItem, n)])}
    assert "确认" not in its[f"C-{n}"].choices and "按备注修改" in its[f"C-{n}"].choices
    assert od.proposal("确认", "", False, has_suggestion=False) == "pending"
    c = _client(code)
    data = c.get(f"/api/projects/{code}/meetings/{mid}/offline.xlsx").content
    r = c.post(f"/api/projects/{code}/meetings/{mid}/offline/import",
               files={"file": ("x.xlsx", _fill(data, {f"C-{n}": ("确认", "")}), "application/octet-stream")})
    assert r.status_code == 200, r.text
    assert next(x for x in r.json()["items"] if x["item_id"] == n)["proposal"] == "pending"
    r = c.post(f"/api/projects/{code}/meetings/{mid}/offline/apply", json={"decisions": [{"item_id": n, "choice": "confirm"}]})
    assert r.status_code == 422 and "建议值" in r.json()["detail"]
    assert _corrections(mid) == []
