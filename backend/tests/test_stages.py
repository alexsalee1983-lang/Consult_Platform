"""四期 A27：阶段自动推进（程序规则：本阶段交付件全部签署即进入下一阶段，只前进不后退，推进记审计 actor=platform）、
启动/分析/验收三段的阶段包（汇报 PPT 草稿 + 各交付件 Word）、本周简报（自动完成 / 人工处理 / 待办，只记计数不记原文）。"""
import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from pptx import Presentation
from sqlalchemy import select

from app.core import audit
from app.core.config import get_settings
from app.core.db import SessionLocal, utcnow
from app.main import app
from app.models import AuditLog, Confirmation, Project
from app.project import stages

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project


@pytest.fixture()
def auto_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "auto_flow", True)


def _project(db, code: str) -> Project:
    return db.scalar(select(Project).where(Project.code == code))


def _sign(code: str, *dcodes: str) -> None:
    with SessionLocal() as db:
        p = _project(db, code)
        for d in p.deliverables:
            if d.code in dcodes:
                d.status = "signed"
        db.commit()


def _phase(code: str) -> int:
    with SessionLocal() as db:
        return _project(db, code).phase


def _advances(code: str) -> list[dict]:
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action == "project.phase_auto").order_by(AuditLog.id))
        return [{"actor": a.actor, **json.loads(a.detail)} for a in rows]


def test_auto_advance_rules(auto_on):
    code = _new_project()
    with SessionLocal() as db:
        assert stages.scan(db, _project(db, code)) == []                 # D1 没签：停在启动
    assert _phase(code) == 0
    _sign(code, "D1")
    with SessionLocal() as db:
        assert stages.scan(db, _project(db, code)) == [code]
        assert stages.scan(db, _project(db, code)) == []                 # 可重复执行，不重复推进
    assert _phase(code) == 1
    adv = _advances(code)
    assert adv == [{"actor": "platform", "from_phase": "启动", "to_phase": "调研", "trigger": "stage_exit"}]

    _sign(code, "D2")                                                     # D3 还没签：停在调研
    with SessionLocal() as db:
        assert stages.scan(db, _project(db, code)) == []
    _sign(code, "D3", "D4", "D5", "D6", "D7")                             # 汇报段没有交付件：直接到验收
    with SessionLocal() as db:
        assert stages.scan(db, _project(db, code)) == [code]
    assert _phase(code) == 5
    assert _advances(code)[-1]["to_phase"] == "验收"

    with SessionLocal() as db:                                            # 只前进不后退
        p = _project(db, code)
        p.deliverables[0].status = "drafting"
        db.commit()
        assert stages.scan(db, p) == []
    assert _phase(code) == 5


def test_auto_advance_off_or_closed(monkeypatch):
    code = _new_project()
    _sign(code, "D1")
    with SessionLocal() as db:
        assert stages.scan(db, _project(db, code)) == []                 # 开关关（测试默认）：什么也不做
    monkeypatch.setattr(get_settings(), "auto_flow", True)
    with SessionLocal() as db:
        p = _project(db, code)
        p.deleted_at = utcnow()
        db.commit()
        assert stages.scan(db, p) == []                                   # 已删除不推进
    assert _phase(code) == 0


@pytest.fixture()
def team():
    code = _new_project()
    mgr = create_user(("consultant",), {code: "manager"})
    c = logged_in_client(app, mgr)
    out = create_user(("consultant",), {"MFG-C": "member"})
    o = logged_in_client(app, out)
    yield code, c, o, mgr[0]
    c.__exit__(None, None, None)
    o.__exit__(None, None, None)


def test_stage_overview(team):
    code, c, o, _ = team
    _sign(code, "D1")
    with SessionLocal() as db:                       # #1204：GET stages 已下线（工序树取代），测试直接读服务
        body = stages.overview(db, db.scalar(select(Project).where(Project.code == code)))
    assert c.get(f"/api/projects/{code}/stages").status_code == 404
    assert body["current"] == "启动" and body["target"] == "调研"
    first = body["phases"][0]
    assert first["name"] == "启动" and first["done"] is True and first["report"] is True
    assert first["deliverables"] == [{"code": "D1", "title": first["deliverables"][0]["title"], "status": "signed"}]
    assert [p["report"] for p in body["phases"]] == [True, False, True, False, False, True]


def test_stage_pack_zip_with_report_and_word(team):
    code, c, o, name = team
    c.put(f"{_base(code)}/outline", json={"titles": ["一句话结论"]})
    assert c.put(f"{_base(code)}/sections/1", json={"body": "**要点**\n- 夜间无人值守 [推断]"}).status_code == 201
    r = c.get(f"/api/projects/{code}/stages/分析/pack")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    ppt = next(n for n in names if n.endswith(".pptx"))
    assert "分析" in ppt and any("⑫" in n and n.endswith(".docx") for n in names)
    prs = Presentation(io.BytesIO(z.read(ppt)))
    texts = ["\n".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame) for s in prs.slides]
    assert code in texts[0] and "分析" in texts[0]
    assert all("草稿" in t for t in texts)                                # 汇报 PPT 一律草稿，人审
    assert any("夜间无人值守" in t for t in texts)
    listing = z.read("清单.txt").decode("utf-8")
    assert "⑫" in listing and "D4" not in listing.replace(code, "")                      # 六期 #920：节点编号 + 中文名

    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                              AuditLog.action == "project.stage_pack")).all()
    assert len(a) == 1 and a[0].actor == name
    assert "夜间无人值守" not in a[0].detail and json.loads(a[0].detail)["phase"] == "分析"

    assert c.get(f"/api/projects/{code}/stages/调研/pack").status_code == 422   # 只有启动、分析、验收出汇报
    assert c.get(f"/api/projects/{code}/stages/不存在/pack").status_code == 422
    assert o.get(f"/api/projects/{code}/stages/分析/pack").status_code == 404


def test_weekly_brief_counts(team):
    code, c, o, name = team
    with SessionLocal() as db:
        p = _project(db, code)
        p.deliverables[0].status = "review"
        db.add(Confirmation(project_id=p.id, kind="contradiction", title="虚拟问题", agent="测试 Agent"))
        db.commit()
        audit.record(db, actor="platform", action="quality.request", result="allowed", project_code=code)
        audit.record(db, actor="platform", action="project.phase_auto", result="allowed", project_code=code)
        audit.record(db, actor=name, action="deliverable.sign", result="allowed", project_code=code)
        audit.record(db, actor=name, action="deliverable.export", result="allowed", project_code=code)  # 只读，不算
        audit.record(db, actor=name, action="deliverable.sign", result="denied", project_code=code)     # 被拒，不算
    with SessionLocal() as db:   # #1196：HTTP 接口已下线，简报只经项目管理周报（pm_line）消费
        b = stages.weekly_brief(db, _project(db, code))
    assert b["auto"]["total"] == 2 and b["manual"]["total"] == 1
    assert b["manual"]["items"] == [{"action": "deliverable.sign", "label": "签署交付件", "count": 1}]
    assert b["todo"]["confirmations"] == 1
    assert b["todo"]["awaiting_sign"] == ["D1"]
    assert "本周自动完成 2 项" in b["text"] and "虚拟问题" not in b["text"]
    with SessionLocal() as db:
        b2 = stages.weekly_brief(db, _project(db, code), now=utcnow() + timedelta(days=8))
    assert b2["auto"]["total"] == 0                                        # 下周看不到上周
    assert o.get(f"/api/projects/{code}/weekly-brief").status_code == 404   # #1196 已下线


def test_weekly_brief_monday_early_beijing(team):
    """北京时间周一 00:00～08:00（UTC 仍是周日）写入的审计也算本周：比较须用 UTC，不能拿 +08:00 跟库里 UTC 文本比。"""
    code, *_ = team
    now = datetime(2026, 11, 29, 16, 40, tzinfo=timezone.utc)          # 北京 11-30 周一 00:40
    with SessionLocal() as db:
        db.add(AuditLog(actor="platform", action="quality.request", result="allowed", project_code=code,
                        at=now - timedelta(minutes=10)))
        db.commit()
        b = stages.weekly_brief(db, _project(db, code), now=now)
    assert b["week_start"] == "2026-11-30" and b["auto"]["total"] == 1


# ---- 五期 A79：关口 1 退出查客户范围签字凭证（审计第三节第 19 条）；无 D1 时读要点卡里程碑、按周预警（第 14 条）----

def _intake_ready_project(lead) -> str:
    """intake 项目，关口 1 进入条件已齐（要点卡已核对、附件三与附件一已签）。"""
    import secrets
    from datetime import date

    from .test_closeout import _card

    code = f"ST-{secrets.token_hex(3).upper()}"
    assert lead.post("/api/projects", json={"code": code, "tier": "standard", "product": "SOC",
                                            "industry": "银行/金融", "intake": True}).status_code == 201
    for k in ("annex3", "annex1"):
        assert lead.post(f"/api/projects/{code}/intake/authorizations",
                         json={"kind": k, "status": "signed", "version": "v1",
                               "signed_on": date.today().isoformat()}).status_code == 200
    _card(code, goal="建立安全运营体系")
    return code


@pytest.fixture()
def lead():
    from app.core.permissions import PROJECT_LEAD

    c = logged_in_client(app, create_user((PROJECT_LEAD,)))
    yield c
    c.close()


def test_gate1_exit_needs_scope_sign_proof(auto_on, lead):
    from datetime import date

    from app.models import User
    from app.project import client_docs, intake

    code = _intake_ready_project(lead)
    with SessionLocal() as db:
        assert intake.gate1_missing(db, _project(db, code)) == []
    _sign(code, "D1")
    with SessionLocal() as db:
        p = _project(db, code)
        assert stages.scan(db, p) == [] and p.phase == 0                     # 没有范围确认单签字凭证：不出启动
        assert "客户范围确认单签字凭证未登记" in stages.overview(db, p)["exit_missing"]
        u = db.scalar(select(User).limit(1))
        client_docs.add_proof(db, u, p, "acceptance", date.today(), 1, "签字页.png", b"png-acceptance")
        assert stages.scan(db, p) == []                                      # 验收单不算范围确认
        client_docs.add_proof(db, u, p, "scope", date.today(), 1, "签字页.png", b"png-scope")
        assert stages.scan(db, p) == [code] and p.phase == 1


def test_legacy_project_gate1_exit_unchanged(auto_on):
    code = _new_project()
    _sign(code, "D1")
    with SessionLocal() as db:
        assert stages.scan(db, _project(db, code)) == [code]


MILESTONES = "启动：第 1～2 周 启动会与 D1\n调研：第 3～5 周 现场调研\n分析：第 6～8 周 差距分析"


def test_plan_writeback_falls_back_to_card_milestones(lead):
    from .test_closeout import _card

    code = _intake_ready_project(lead)
    _card(code, milestones=MILESTONES, period="2027-01-05 至 2027-03-30")
    with SessionLocal() as db:
        p = _project(db, code)
        assert stages.plan_writeback(db, p, "test") is True
        assert p.next_milestone == "启动（第 1～2 周）：启动会与 D1" and p.total_weeks == 12


def test_schedule_warning_by_week(lead):
    from datetime import date

    from .test_closeout import _card

    code = _intake_ready_project(lead)
    _card(code, milestones=MILESTONES, period="2027-01-05 至 2027-03-30")
    with SessionLocal() as db:
        p = _project(db, code)
        ok = stages.schedule(db, p, today=date(2027, 1, 12))               # 第 2 周，仍在启动：按期
        assert ok["week"] == 2 and ok["late"] is False
        late = stages.schedule(db, p, today=date(2027, 1, 20))             # 第 3 周还没出启动：预警
        assert late["late"] is True and "启动" in late["reasons"][0]
        p.phase = 1
        db.commit()
        assert stages.schedule(db, p, today=date(2027, 1, 20))["late"] is False
        assert stages.schedule(db, p, today=date(2027, 2, 10))["late"] is True   # 第 6 周还在调研
