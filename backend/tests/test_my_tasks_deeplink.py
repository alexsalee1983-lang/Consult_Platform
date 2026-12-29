"""六期 F2（走查 14 条）：任务卡深链直达要办的那一项；驾驶舱“本项目待办 · 逾期”；卡片 ≤15 分钟；
全组与“我的”同一排序口径；不在本人清单里的卡告诉在谁那里。"""
import secrets
from datetime import timedelta

from app.core import clock
from app.core.db import SessionLocal
from app.main import app
from app.models import Confirmation, KbGap, Project, User
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client


def _project() -> tuple[str, int]:
    code = f"DL-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        db.add(p)
        db.commit()
        return code, p.id


def test_confirmation_card_deep_links_to_the_card_and_flags_overdue():
    code, pid = _project()
    pm = create_user(("consultant",), {code: "manager"})
    with SessionLocal() as db:
        db.add_all([Confirmation(project_id=pid, kind="scope", title="确认值班模式", agent="方案设计 Agent", recommendation="A"),
                    Confirmation(project_id=pid, kind="scope", title="超时未定", agent="方案设计 Agent", recommendation="A",
                                 remind_stage=1)])
        db.commit()
        ids = {c.title: c.id for c in db.query(Confirmation).filter(Confirmation.project_id == pid)}
    with logged_in_client(app, pm) as c:
        tasks = [t for t in c.get("/api/my-tasks").json()["tasks"] if t["project_code"] == code]
    fresh = next(t for t in tasks if t["ref_id"] == ids["确认值班模式"])
    late = next(t for t in tasks if t["ref_id"] == ids["超时未定"])
    assert fresh["link"] == f"/project/{code}?focus=card:{ids['确认值班模式']}"
    assert fresh["overdue"] is False and late["overdue"] is True
    assert all(t["part"] == 0 for t in tasks)


def test_overdue_by_due_date():
    t = mt.Task(kind="selfeval", ref_id=1, title="x", link="/", due=clock.today() - timedelta(days=1))
    assert t.overdue_on(clock.today()) is True
    assert mt.Task(kind="selfeval", ref_id=2, title="y", link="/", due=clock.today()).overdue_on(clock.today()) is False


def test_long_batch_card_splits_into_parts_of_at_most_15_minutes():
    big = mt.Task(kind="kb_content", ref_id=7, title="批次 B1 待审", link="/kb/review?batch=B1", count=7)
    small = mt.Task(kind="kb_content", ref_id=8, title="批次 B2 待审", link="/kb/review?batch=B2", count=3)
    one = mt.Task(kind="domain_review", ref_id=9, title="统一域", link="/kb/signoff", count=1)
    out = mt.split_long([big, small, one])
    parts = [t for t in out if t.ref_id == 7]
    assert [(t.count, t.part) for t in parts] == [(3, 1), (3, 2), (1, 3)]
    assert all(t.minutes <= mt.CARD_MAX_MINUTES and t.link == big.link for t in parts)
    assert parts[0].title == "批次 B1 待审（第 1/3 份，3 条）"
    assert [t for t in out if t.ref_id == 8][0].part == 0       # 15 分钟以内不拆
    assert [t for t in out if t.ref_id == 9][0].part == 0       # 单条不拆


def test_group_queue_sorted_by_priority_like_mine():
    key = f"grp-{secrets.token_hex(4)}"
    with SessionLocal() as db:
        db.add(KbGap(gap_key=key, need="条目", status="open", route="extract", assignee="expert_x", remind_stage=1))
        db.commit()
    expert = logged_in_client(app, create_user(("knowledge_expert",)))
    rows = expert.get("/api/my-tasks/group").json()["rows"]
    pri = [r["priority"] for r in rows]
    assert pri == sorted(pri, reverse=True) and all(p > 0 for p in pri)


def test_locate_tells_who_holds_a_knowledge_card_but_not_project_cards():
    name = "ex_" + secrets.token_hex(4)
    create_user(("knowledge_expert",), username=name)
    with SessionLocal() as db:
        u = db.query(User).filter(User.username == name).one()
        u.display_name = "陈专家"
        g = KbGap(gap_key=f"loc-{secrets.token_hex(4)}", need="条目", status="open", route="extract", assignee=name)
        db.add(g)
        db.commit()
        gid = g.id
    code, pid = _project()
    with SessionLocal() as db:
        cf = Confirmation(project_id=pid, kind="scope", title="别人的项目卡", agent="方案设计 Agent")
        db.add(cf)
        db.commit()
        cid = cf.id
    consultant = logged_in_client(app, create_user(("consultant",)))
    r = consultant.get(f"/api/my-tasks/locate?kind=kb_gap&ref_id={gid}")
    assert r.status_code == 200 and r.json()["state"] == "other" and r.json()["who"] == "陈专家"
    r = consultant.get(f"/api/my-tasks/locate?kind=confirmation&ref_id={cid}")
    assert r.json() == {"state": "none", "who": "", "title": ""}      # 非成员不外露项目卡
    assert consultant.get("/api/my-tasks/locate?kind=kb_gap&ref_id=999999").json()["state"] == "none"


def _user(name: str) -> User:
    with SessionLocal() as db:
        u = db.query(User).filter(User.username == name).one()
        db.expunge(u)
        return u


def test_confirmation_cards_go_to_owner_not_every_member():
    """CS6：发起对话的顾问是处理人；无发起人的平台卡归项目经理；升级后同时进项目经理清单。"""
    code, pid = _project()
    a = create_user(("consultant",), {code: "member"})[0]
    b = create_user(("consultant",), {code: "member"})[0]
    pm = create_user(("consultant",), {code: "manager"})[0]
    with SessionLocal() as db:
        cards = {"mine": Confirmation(project_id=pid, kind="scope", title="A 的卡", agent="x", created_by=a),
                 "up": Confirmation(project_id=pid, kind="scope", title="A 的卡已升级", agent="x", created_by=a,
                                    remind_stage=2),
                 "plat": Confirmation(project_id=pid, kind="scope", title="平台卡", agent="x"),
                 "gone": Confirmation(project_id=pid, kind="scope", title="离组人的卡", agent="x", created_by="nobody")}
        db.add_all(cards.values())
        db.commit()
        ids = {k: c.id for k, c in cards.items()}

    def seen(name: str) -> set[str]:
        with SessionLocal() as db:
            got = {t.ref_id for t in mt.collect(db, _user(name), routed=True) if t.kind == "confirmation"}
        return {k for k, i in ids.items() if i in got}

    assert seen(a) == {"mine", "up"}
    assert seen(b) == set()
    assert seen(pm) == {"up", "plat", "gone"}
    with SessionLocal() as db:                 # 处理入口（routed=False）不收紧：成员照旧能办
        assert ids["mine"] in {t.ref_id for t in mt.collect(db, _user(b)) if t.kind == "confirmation"}


def test_deletion_card_links_to_the_request_and_early_start_card_for_lead():
    from app.models import ProjectDeletion
    code, pid = _project()
    with SessionLocal() as db:
        p = db.get(Project, pid)
        p.early_start_on = clock.today() - timedelta(days=3)
        d = ProjectDeletion(project_id=pid, kind="early", status="pending", requested_by="someone_else",
                            due_by=clock.today() + timedelta(days=10))
        db.add(d)
        db.commit()
        did = d.id
    lead = create_user(("project_lead",))[0]
    with SessionLocal() as db:
        tasks = mt.collect(db, _user(lead), routed=True)
    dl = next(t for t in tasks if t.kind == "deletion" and t.ref_id == did)
    assert dl.link == f"/deletions?id={did}"   # issue 2071：60-v10 左栏三项入口，资料删除单独一页
    es = next(t for t in tasks if t.kind == "early_start" and t.ref_id == pid)
    assert es.link == f"/my-tasks?focus=early_start:{pid}" and mt.GROUP_OF[es.kind] == "approve"   # issue 2071：总成 5.x 我的任务›审批与认可
    assert es.minutes <= mt.CARD_MAX_MINUTES and es.action == "去确认"


def test_times_shown_in_beijing_time():
    from datetime import datetime, timezone
    assert f"{mt.beijing(datetime(2026, 12, 7, 16, 30)):%m-%d %H:%M}" == "12-08 00:30"
    assert f"{mt.beijing(datetime(2026, 12, 7, 1, 0, tzinfo=timezone.utc)):%H:%M}" == "09:00"


# 结构守卫（A196 #1440 核对）：按源码文本断言是有意的（跨文件/跨语言契约），行为测试替代不了。
def test_every_task_link_is_a_frontend_route_with_contract_params():
    """契约：任务卡 link 的路径都在 App.jsx 路由内，查询参数只用落点页会读的那几个（不留死参数）。"""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    app_jsx = (root / "frontend/src/App.jsx").read_text(encoding="utf-8")
    routes = set(re.findall(r'path="(/[^"]*)"', app_jsx))
    nested = re.findall(r'<Route path="([a-z][^"]*)"', app_jsx)
    routes |= {f"/project/:code/{n}" for n in nested}
    legacy = re.search(r"LEGACY = \{([^}]*)\}", (root / "frontend/src/cockpit/navTree.js").read_text(encoding="utf-8"))
    routes |= {f"/project/:code/{k}" for k in re.findall(r"(\w+):", legacy.group(1))} if legacy else set()   # 旧段名由 Legacy 路由改道
    nav_tree = (root / "frontend/src/cockpit/navTree.js").read_text(encoding="utf-8")
    routes |= {f"/project/:code/{k}" for k in re.findall(r'\["([a-z0-9]+-[a-z0-9-]+)", "', nav_tree)}   # 工序树子项路由（STEP_SEGS，如 p0-contract）
    dm = re.search(r"DM_TABS = \[(.*?)\];", nav_tree)
    routes |= {f"/project/:code/{k}" for k in re.findall(r'\["([a-z]+)", "', dm.group(1))} if dm else set()   # 交付管理四页签（docs/plan/change/exc，A171）
    meet = re.search(r"const MEET_PAGES = Object.fromEntries\(\[([^\]]*)\]", app_jsx)
    routes |= {f"/project/:code/{k}" for k in re.findall(r'"([a-z0-9-]+)"', meet.group(1))} if meet else set()   # 会议页段（含 mm 月度例会）
    pats = [re.compile("^" + re.sub(r":\w+", r"[^/]+", r) + "$") for r in routes]
    allowed = {"focus", "id", "trade", "tab", "batch", "gap", "fill", "q", "topic",
               "trial", "pool", "golden", "discovery", "calibration", "domains", "card", "approval",
               "extraction", "interview", "ask", "kind", "d", "ref", "project", "pn",
               "day", "stage", "alarm", "pack", "view"}   # view：项目全景视图（issue 2013，ProjectFactsPage 读 ?view=）；alarm、pack：来源与采集页入库报警行、下发包行（#1907 AC-kact-06）
                  # stage：会议页三段（MeetingTabs 读 ?stage=，A222 回流卡落 post）；day：驻场日报日期（issue 1345，OnsiteDaily 读 ?day=）   # 我的任务抽屉直开参数（#923、B49）；d：交付件，docs 页按它转到所属工序页（工作项 1236）；ref/project 单卡处理页（#1234，卡面读 project）；pn 计划与人日子页签（#1298）
    src = "".join((root / "backend/app" / f).read_text(encoding="utf-8") for f in
                  ("project/my_tasks.py", "project/capacity_trade.py", "agents/chat_help.py"))
    links = re.findall(r'link=f?"(/[^"]*)"', src) + re.findall(r'"link": f?"(/[^"]*)"', src)
    assert len(links) >= 10
    from app.project import meetings
    links = [raw.replace("{page}", seg) for raw in links          # A188：会议卡按会议类别落页，逐个类别核路由
             for seg in ({*meetings.PAGES.values(), meetings.page(""), "n2-run"} if "{page}" in raw else {""})]
    for raw in links:
        path, _, query = re.sub(r"\{[^}]*\}", "X", raw).partition("?")
        path = path.split("#")[0]
        assert any(p.match(path) for p in pats), raw
        for kv in filter(None, query.split("&")):
            assert kv.split("=")[0] in allowed, raw


# 结构守卫（A196 #1440 核对）：按源码文本断言是有意的（跨文件/跨语言契约），行为测试替代不了。
def test_selfeval_task_lands_on_prep_survey_tab():
    """issue 924：四期输入页已删，自评包催办落到 现场访谈 › 准备 › 问卷对齐（自评包在这一页签）。"""
    import inspect
    src = inspect.getsource(mt)
    assert 'link=f"/project/{code}/n2-prep?tab=survey"' in src
    assert "#stage-prep" not in src


# 结构守卫（A196 #1440 核对）：按源码文本断言是有意的（跨文件/跨语言契约），行为测试替代不了。
def test_no_task_card_links_to_retired_kb_pages():
    """#1234 K2：旧审批页 /kb/review、/kb/bench、/kb/signoff 已下线（只剩跳转），任务卡不再链过去（含条件表达式的另一支）。"""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    src = "".join((root / "backend/app" / f).read_text(encoding="utf-8") for f in
                  ("project/my_tasks.py", "project/capacity_trade.py", "agents/chat_help.py"))
    assert not re.findall(r'f?"/kb/(?:review|bench|signoff)\b[^"]*"', src)


def test_unbatched_group_card_lands_on_card_page():
    rows = [mt.Task(kind="kb_content", ref_id=i, title=f"v{i}", link=f"/kb/card/version?version={i}", tab="queue", batch="")
            for i in range(1, mt.GROUP_MIN + 1)]
    [card] = mt._group_kb(rows)
    assert card.link == "/kb/card/version?tab=queue"
