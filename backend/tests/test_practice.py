"""六期 #1251 练习项目：每人一份虚拟 BANK-A 副本，预置到中期汇报前，可重置，不计入组合、团队负载、指标，不进项目卡片列表。"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Confirmation, Project, User
from app.project import configs, confirmations, practice
from app.services import indicators

from .conftest import create_user, logged_in_client

LEAD = ("consultant", "project_lead")


def _uid(name: str) -> int:
    with SessionLocal() as db:
        return db.scalar(select(User.id).where(User.username == name))


def _preset_open(c, code: str) -> int:
    """三张预置待确认卡 + 两张 D4 客户批注。按预置卡（kind, title）精确计数：样例导入时 Agent 视同片其他测试导入的题库/知识
    还可能多发低置信、来源冲突等卡（pg 分片偶发 6==5），不计。"""
    preset = {(k, t) for k, t, _ in practice._CARDS}
    return sum((x["kind"], x["title"]) in preset or x["kind"] == confirmations.FEEDBACK_KIND
               for x in c.get(f"/api/projects/{code}/confirmations?status=open").json())


def test_reset_creates_preset_copy_and_lists_8_steps():
    u = create_user(LEAD)
    code = f"PRACTICE-{_uid(u[0])}"
    with logged_in_client(app, u) as c:
        r = c.get("/api/practice")
        assert r.status_code == 200 and r.json()["code"] is None
        assert [s["name"] for s in r.json()["steps"]] == ["看主页", "改访谈提纲", "导入现场观察表", "定案访谈后待确认",
                                                          "合并客户批注", "处理一次关口迟签", "导出看自动检查", "写复盘"]
        r = c.post("/api/practice/reset")
        assert r.status_code == 200 and r.json()["code"] == code
        d = c.get(f"/api/projects/{code}").json()
        assert d["phase_name"] == "分析" and d["week"] == 7 and d["tier"] == "standard"
        st = {x["code"]: x["status"] for x in d["deliverables"]}
        # issue 1282：D4 已签署、待客户确认（迟签 +7 天样例）；三张待确认卡 + 两张 D4 客户批注
        assert (st["D1"], st["D2"], st["D3"], st["D4"]) == ("signed", "signed", "review", "signed")
        assert _preset_open(c, code) == 5
        assert code not in [p["code"] for p in c.get("/api/projects").json()]   # 不进项目卡片列表，只在练习块进入
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert p.flowback_allowed is False                                          # 不回流知识中心
        assert db.scalar(select(AuditLog.id).where(AuditLog.action == "project.practice_reset",
                                                   AuditLog.project_code == code)) is not None


def test_reset_wipes_changes_and_keeps_code():
    u = create_user(("consultant",))
    with logged_in_client(app, u) as c:
        code = c.post("/api/practice/reset").json()["code"]
        cid = next(x["id"] for x in c.get(f"/api/projects/{code}/confirmations?status=open").json()
                   if x["kind"] == confirmations.FEEDBACK_KIND)
        with SessionLocal() as db:
            db.get(Confirmation, cid).status = "resolved"
            db.commit()
        assert _preset_open(c, code) == 4
        assert c.post("/api/practice/reset").json()["code"] == code
        assert _preset_open(c, code) == 5       # 回到初始数据
    with SessionLocal() as db:
        old = db.scalars(select(Project).where(Project.code.like(f"{code}~%"))).all()
        assert len(old) == 1 and old[0].deleted_at is not None                       # 旧副本改名留痕


def test_reset_twice_within_one_second_no_500():
    """CI 模糊测试连点重置：同一秒内多次重置，旧副本留痕代号不能撞（曾按秒取时间戳导致唯一约束 500）。"""
    u = create_user(("consultant",))
    with logged_in_client(app, u) as c:
        codes = [c.post("/api/practice/reset").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 200]


def test_each_user_only_sees_own_copy():
    a, b = create_user(("consultant",)), create_user(("consultant",))
    with logged_in_client(app, a) as c:
        code = c.post("/api/practice/reset").json()["code"]
    with logged_in_client(app, b) as c:
        assert c.get(f"/api/projects/{code}").status_code == 404


def test_not_counted_in_portfolio_team_load_and_indicators():
    lead = create_user(LEAD)
    start = datetime.now(timezone.utc) - timedelta(days=1)
    with logged_in_client(app, lead) as c:
        before = {r["name"]: r["projects"] for r in c.get("/api/portfolio/team-load").json()["rows"]}
        code = c.post("/api/practice/reset").json()["code"]
        assert code not in [i["code"] for i in c.get("/api/portfolio").json()]
        after = {r["name"]: r["projects"] for r in c.get("/api/portfolio/team-load").json()["rows"]}
        assert after.get(lead[0], 0) == before.get(lead[0], 0)
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        assert pid not in practice.real_ids(db)
        assert indicators.compute(db, start, datetime.now(timezone.utc))   # 默认口径带上排除，能正常算


def test_practice_prefix_reserved_for_real_projects():
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == create_user(LEAD)[0]))
        try:
            configs.create(db, actor=u.username, code="PRACTICE-9", tier="standard", manager=u, product="SOC")
            raise AssertionError("应拒绝")
        except configs.CreateError as e:
            assert e.status == 422


def _practice_project(db, roles=LEAD) -> Project:
    u = db.scalar(select(User).where(User.username == create_user(roles)[0]))
    practice.reset(db, u)
    return practice.current(db, u)


def test_autoflow_skips_practice(monkeypatch):
    """初审 1：练习项目不被自动推进起 Agent（不产生真实模型调用和运行计数）。"""
    from app.core.config import get_settings
    from app.core.db import utcnow
    from app.project import autoflow

    monkeypatch.setattr(get_settings(), "auto_flow", True)
    seen: list[int] = []
    monkeypatch.setattr(autoflow, "_evidence_ready", lambda db, p: seen.append(p.id))
    with SessionLocal() as db:
        p = _practice_project(db)
        assert autoflow.scan_runs(db, p, now=utcnow() + timedelta(hours=48)) == []
        assert p.id not in seen


def test_kb_gap_demand_skips_practice(monkeypatch):
    """初审 2：每人一份的 SOC 练习项目不计入知识缺口需求，也不算“做过同类项目的人”。"""
    from datetime import date

    from app.kb import gap_plan

    monkeypatch.setattr(gap_plan, "_evalsets", lambda paths: [
        {"product": "SOC", "chapters": [{"step": "D1", "expect": ["GAP.PRACTICE.1"]}]}])
    name = create_user(("consultant",))[0]
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        practice.reset(db, u)
        p = practice.current(db, u)
        assert p.id not in gap_plan._products(db)
        out = gap_plan.demand(db, date.today())
        assert p.id not in out.get("GAP.PRACTICE.1", {}).get("projects", set())
        assert name not in gap_plan._veterans(db, {"SOC"})


def test_week_meetings_skip_practice():
    """初审 3：主页“本周客户会”不列练习项目的会议节点。"""
    from app.project import pm_line

    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == create_user(LEAD)[0]))
        practice.reset(db, u)
        code = practice.code_of(u)
        assert all(i["project_code"] != code for i in pm_line.week_meetings(db, u)["items"])
        assert all(not practice.is_practice(i["project_code"])
                   for d in range(0, 84, 7)
                   for i in pm_line.week_meetings(db, u, datetime.now(timezone.utc).date() + timedelta(days=d))["items"])


def test_automation_acceptance_skips_practice():
    """初审 3：F2 验收指标不计练习项目的审计行。"""
    from app.core import audit
    from app.services import automation_ledger

    start = datetime.now(timezone.utc) - timedelta(minutes=1)
    with SessionLocal() as db:
        p = _practice_project(db)
        base = automation_ledger.acceptance(db, start, datetime.now(timezone.utc) + timedelta(minutes=1))
        audit.record(db, actor="platform", action=automation_ledger.FACT_AUTO, result="allowed", project_code=p.code)
        after = automation_ledger.acceptance(db, start, datetime.now(timezone.utc) + timedelta(minutes=1))
        assert after == base


# ---- issue 1282：8 步专用样例数据 ----

TAG = "PRACT"
BANK = [{"id": f"SOC-{TAG}-00{i}", "product": "SOC", "control_ids": [f"SOC.PRC.9{i}"], "kind": "closed",
         "stem": f"练习题 {i}", "options": [{"key": "A", "level": 1, "text": "没有"}, {"key": "B", "level": 3, "text": "有"},
                                            {"key": "X", "level": None, "text": "不清楚"}]} for i in (1, 2)]


def test_reset_seeds_samples_for_each_step():
    from app.models import Evidence, InterviewSchedule
    from app.project import confirmations, export_check, pm_line, post_interview, survey

    with SessionLocal() as db:
        survey.import_bank(db, BANK)
    u = create_user(LEAD)
    with logged_in_client(app, u) as c:
        code = c.post("/api/practice/reset").json()["code"]
        code = c.post("/api/practice/reset").json()["code"]          # 重置两次：样例不累加
        saved = c.get(f"/api/projects/{code}/survey/interview-plan/saved").json()
        assert saved["status"] == "draft" and len(saved["sessions"]) >= 2              # 1 访谈提纲（日程草稿）
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert db.query(InterviewSchedule).filter_by(project_id=p.id).count() == 1
        obs = db.scalars(select(Evidence).where(Evidence.project_id == p.id, Evidence.kind == "observation")).all()
        assert len(obs) == 2 and all("练习样例" in e.title for e in obs)               # 2 现场观察表
        kinds = {q["kind"] for q in post_interview.view(db, p)["questions"]}
        assert {"conflict", "low_conf"} <= kinds                                       # 3 访谈后待确认
        fb = db.scalars(select(Confirmation).where(Confirmation.project_id == p.id,
                                                   Confirmation.kind == confirmations.FEEDBACK_KIND)).all()
        assert len(fb) == 2 and {c.deliverable_code for c in fb} == {"D4"}             # 4 D4 客户批注
        late = [x for x in pm_line.chase(db, p)["items"] if x.get("code") == "D4"]
        assert late and late[0]["overdue"] and late[0]["late_days"] == 7               # 5 关口迟签 +7 天
        d4 = next(d for d in p.deliverables if d.code == "D4")
        hit = {x["key"]: x["level"] for x in export_check.precheck(db, p, d4)["items"]}
        assert hit["deid"] == "warn"                                                    # 6 导出前检查命中
