"""六期 A174：顾问首页 / 我的任务顶部“本周客户会”（拍板 10，54-v4 我的任务右栏）。

跨项目列本人所在项目本周（周一～周日）的客户会，点项进对应会议节点；
v4 自检：本周会议数与各项目主计划里的会议节点一致。虚拟客户，项目用 test_deliverables._new_project 现建。
"""
from datetime import date

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import Project, User
from app.project import pm_line

from .conftest import create_user, logged_in_client
from .test_contract_a40 import _card, _store
from .test_deliverables import _new_project

PERIOD = "2027-01-04 至 2027-03-29"
MILESTONES = ("启动：第 1～2 周 启动会与 D1\n调研：第 3～5 周 现场调研\n"
              "分析：第 6～8 周 中期汇报\n设计：第 9～11 周 方案评审会")
WED = date(2027, 1, 13)          # 本周 01-11（周一）～01-17（周日）


def _setup(milestones: str = MILESTONES) -> str:
    code = _new_project()
    _store(code, _card(period=PERIOD, milestones=milestones))
    return code


def _week(username: str, today: date) -> dict:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == username))
        return pm_line.week_meetings(db, user, today=today)


def test_meeting_name_only_meetings():
    assert pm_line.meeting_name("启动会与 D1") == "启动会"
    assert pm_line.meeting_name("中期汇报") == "中期汇报"
    assert pm_line.meeting_name("方案评审会") == "方案评审会"
    assert pm_line.meeting_name("现场调研") == ""
    assert pm_line.meeting_name("差距分析") == ""


def test_week_lists_member_projects_meetings_only():
    mine, other = _setup(), _setup()
    me = create_user(("consultant",), {mine: "member"})[0]
    w = _week(me, WED)
    assert w["from"] == "2027-01-11" and w["to"] == "2027-01-17"
    assert [(m["project_code"], m["name"], m["date"]) for m in w["items"]] == [(mine, "启动会", "2027-01-17")]
    item = w["items"][0]
    assert item["link"] == f"/project/{mine}/n1-meet"   # A188（N-01）：落到会议页，不再落材料页
    assert "D1" not in item["name"]                                  # 顾问界面不出现 D1～D8
    assert all(m["project_code"] != other for m in w["items"])       # 非成员项目不列


def test_week_count_matches_project_meeting_nodes():
    """v4 自检：本周会议数 = 各项目主计划里落在本周的会议节点数。"""
    # 会议节点日 = 该行周次的末日（产出里写的日期不算）；b 的中期汇报第 2 周末 = 01-17，进主计划
    a, b = _setup(), _setup("启动：第 1～2 周 资料清单\n调研：第 2 周 中期汇报")
    me = create_user(("consultant",), {a: "member", b: "manager"})[0]
    for today in (WED, date(2027, 1, 20), date(2027, 2, 24), date(2027, 3, 17)):
        w = _week(me, today)
        with SessionLocal() as db:
            nodes = 0
            for code in (a, b):
                plan = pm_line.plan(db, db.scalar(select(Project).where(Project.code == code)), today=today)
                nodes += sum(1 for x in plan["milestones"] if pm_line.meeting_name(x["what"])
                             and x["predicted"] and w["from"] <= x["predicted"] <= w["to"])
        assert len(w["items"]) == nodes, today
    got = [(m["project_code"], m["name"], m["link"]) for m in _week(me, WED)["items"]]
    assert set(got) == {(a, "启动会", f"/project/{a}/n1-meet"), (b, "中期汇报", f"/project/{b}/n3-meet")}


def test_api_week_meetings_shape_and_auth():
    code = _setup()
    me = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    r = me.get("/api/my-tasks/meetings")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) >= {"from", "to", "items"}


def test_meeting_page_by_name_and_stage():
    """A188（N-01）：会议名 / 会议类别 → 工序会议页（54-v4 n1/n3/n4/n5-meet、mm），认不出的会退回主计划。"""
    from app.project import meetings

    assert pm_line.meeting_page("启动会", "启动") == "n1-meet"
    assert pm_line.meeting_page("中期汇报", "调研") == "n3-meet"
    assert pm_line.meeting_page("方案评审会", "设计") == "n4-meet"
    assert pm_line.meeting_page("结项汇报", "验收") == "n5-meet"
    assert pm_line.meeting_page("月度例会", "分析") == "mm"
    assert pm_line.meeting_page("汇报会", "启动") == "n1-meet"           # 名字认不出按阶段
    assert pm_line.meeting_page("汇报会", "") == "plan"
    assert [meetings.page(k) for k in ("kickoff", "midterm", "review", "closing", "monthly", "onsite")] == \
        ["n1-meet", "n3-meet", "n4-meet", "n5-meet", "mm", "n2-run"]
