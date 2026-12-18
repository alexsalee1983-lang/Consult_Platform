"""六期 B49④：萃取访谈（docs/交付链人机分工与页面.md 第九节 6 ④）。

每月每产品最多 1 次；选题取缺口池“公司做法”（route=extract）且近期需求 ≥ 1 的缺口；受访人按项目履历（单人负担封顶）；
kb-builder 经 agents/call.py 备提纲（失败、演示、命中机密级用模板）；预约进受访人与知识专家的“我的任务”；
转写稿过机密级检测，受访人确认后才投料拆条目，退回清空；贡献者看得到条目数。开关跟 SILENT_MINING。虚拟客户。"""
import secrets
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ExtractionInterview, KbGap, KbUpload, Project, ProjectConfig, User
from app.project import extraction_trigger as et
from app.project import interview as iv
from app.services import gateway, storage

from .conftest import create_user, logged_in_client

NOW = datetime(2026, 12, 3, 2, 0, tzinfo=timezone.utc)


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setattr(get_settings(), "f4_revision_mining", True)
    monkeypatch.setattr(get_settings(), "silent_mining", True)
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, ct: None)
    monkeypatch.setattr(storage, "stat", lambda area, key: None)       # #1586 版式认可卡来源读模板索引
    calls: list[str] = []

    def fake(db, code, msg, **kw):
        calls.append(msg)
        return SimpleNamespace(completion=SimpleNamespace(text="1. 公司通常怎么做？\n2. 经验阈值是多少？", demo=False))

    monkeypatch.setattr(iv.call, "call", fake)
    with SessionLocal() as db:
        db.execute(delete(ExtractionInterview))
        db.commit()
    return calls


def _product_world(monkeypatch, n_projects: dict[str, int]) -> tuple[str, int, dict[str, tuple]]:
    """一个独立产品：若干项目，成员按给定的项目数；一条“公司做法”缺口；一位知识专家。"""
    prod = "T" + secrets.token_hex(2).upper()
    users = {name: create_user(("consultant",)) for name in n_projects}
    expert = create_user(("knowledge_expert",))
    with SessionLocal() as db:
        ids = {name: db.scalar(select(User.id).where(User.username == u[0])) for name, u in users.items()}
        eid = db.scalar(select(User.id).where(User.username == expert[0]))
        for i in range(max(n_projects.values())):
            p = Project(code=f"B49-{secrets.token_hex(3).upper()}", service="SOC", industry="银行", tier="standard")
            db.add(p)
            db.flush()
            db.add(ProjectConfig(project_id=p.id, product=prod, modules=[], product_version="1", snapshot={}))
            from app.models import ProjectMember
            for name, k in n_projects.items():
                if i < k:
                    db.add(ProjectMember(project_id=p.id, user_id=ids[name], project_role="member", added_by="t"))
        g = KbGap(gap_key=f"slot:{prod}:practice.{secrets.token_hex(2)}", need="实践", status="open",
                  route="extract", demand=2, score=1.5)
        db.add(g)
        db.add(KbGap(gap_key=f"slot:{prod}:basis.{secrets.token_hex(2)}", need="法规", status="open",
                     route="collect", demand=9, score=9))           # 法规类不进访谈
        db.commit()
        gid = g.id
    monkeypatch.setattr(et, "_experts", lambda db: [eid])
    return prod, gid, {**users, "expert": expert}


def _mine(prod: str) -> list[ExtractionInterview]:
    with SessionLocal() as db:
        rows = list(db.scalars(select(ExtractionInterview).where(ExtractionInterview.product == prod)))
        for r in rows:
            db.expunge(r)
        return rows


def test_off_by_default(monkeypatch):
    monkeypatch.setattr(get_settings(), "silent_mining", False)
    with SessionLocal() as db:
        assert iv.plan_month(db, NOW)["scheduled"] == 0


def test_plan_month_topic_person_outline(on, monkeypatch):
    prod, gid, us = _product_world(monkeypatch, {"veteran": 3, "newbie": 1})
    with SessionLocal() as db:
        iv.plan_month(db, NOW)
    rows = _mine(prod)
    assert len(rows) == 1
    r = rows[0]
    assert r.gap_id == gid and r.interviewee == us["veteran"][0] and r.expert == us["expert"][0]
    assert r.outline_by == "agent" and "经验阈值" in r.outline and r.month == "2026-12"
    assert any(prod in m and "客户名称" in m for m in on)               # 提纲消息只有产品和缺口键
    with SessionLocal() as db:                                        # 同月不再排
        iv.plan_month(db, NOW)
    assert len(_mine(prod)) == 1
    with SessionLocal() as db:                                        # 下月：同一缺口 180 天内不再选、老手 90 天内不再受访
        db.add(KbGap(gap_key=f"slot:{prod}:practice.z{secrets.token_hex(2)}", need="实践", status="open",
                     route="extract", demand=1, score=0.5))
        db.commit()
        iv.plan_month(db, datetime(2027, 1, 5, tzinfo=timezone.utc))
    rows = sorted(_mine(prod), key=lambda x: x.id)
    assert len(rows) == 2 and rows[1].gap_id != gid and rows[1].interviewee == us["newbie"][0]


def test_outline_message_only_product_and_gap_key(on, monkeypatch):
    """六期 #1490（审视 4.4）：kb-builder 是知识侧 Agent，萃取访谈只给它产品与缺口键（选题依据的需求数等聚合计数
    只在平台内用），不给项目编号、成员、客户资料；提纲消息逐字锁住，改动须同步本测试。"""
    prod, gid, us = _product_world(monkeypatch, {"x": 2})
    with SessionLocal() as db:
        iv.plan_month(db, NOW)
        gap_key = db.get(KbGap, gid).gap_key
        codes = [c for c, in db.execute(select(Project.code).join(ProjectConfig, ProjectConfig.project_id == Project.id)
                                         .where(ProjectConfig.product == prod))]
    msgs = [m for m in on if prod in m]
    assert len(msgs) == 1 and codes
    assert msgs[0] == (f"请为一次约 15 分钟的萃取访谈备提纲。产品：{prod}；主题：公司做法缺口“{gap_key}”。"
                       "列 5～8 个问题，按做法步骤、经验数值与阈值、常见坑、适用条件、可沉淀的模板排列；"
                       "只问公司做法和经验，不要求受访人提供客户名称、项目代号或客户原文。只输出问题列表。")
    assert not any(c in msgs[0] for c in codes) and not any(u[0] in msgs[0] for u in us.values())


def test_outline_falls_back_to_template(on, monkeypatch):
    prod, _, _ = _product_world(monkeypatch, {"a": 1})

    def boom(*a, **kw):
        raise gateway.GatewayError("模型不可用")

    monkeypatch.setattr(iv.call, "call", boom)
    with SessionLocal() as db:
        iv.plan_month(db, NOW)
    r = _mine(prod)[0]
    assert r.outline_by == "template" and r.outline == iv.TEMPLATE


def test_my_tasks_transcript_confirm_flow(on, monkeypatch):
    # #1107：共享库里别的测试留下的知识卡（槽位签认等）会占满知识卡上限，把访谈卡挤进排队；本测试只验访谈流程，放开上限
    monkeypatch.setattr(get_settings(), "tasks_knowledge_cap", 10**6)
    monkeypatch.setattr(get_settings(), "tasks_expert_week_minutes", 10**6)
    prod, _, us = _product_world(monkeypatch, {"vet": 2})
    with SessionLocal() as db:
        iv.plan_month(db, NOW)
    iid = _mine(prod)[0].id
    vet, expert, outsider = us["vet"], us["expert"], create_user(("consultant",))
    with logged_in_client(app, expert) as c:
        t = next(t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "interview" and t["ref_id"] == iid)
        assert t["action"] == "上传转写稿" and t["link"] == f"/my-tasks?interview={iid}"
        assert c.post(f"/api/interviews/{iid}/confirm").status_code == 403     # 只有受访人能确认
        r = c.post(f"/api/interviews/{iid}/transcript", json={"text": "管理员口令是 P@ssw0rd123!，密钥 AKIAIOSFODNN7EXAMPLE"})
        assert r.status_code == 422                                           # 机密级检测
        r = c.post(f"/api/interviews/{iid}/transcript", json={"text": "我们通常先做资产梳理，再按三级分级。"})
        assert r.status_code == 200 and r.json()["status"] == "transcribed"
        assert not [t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "interview" and t["ref_id"] == iid]
    with logged_in_client(app, outsider) as c:
        assert c.get(f"/api/interviews/{iid}").status_code == 404
        assert not [t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "interview"]
    with logged_in_client(app, vet) as c:
        t = next(t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "interview")
        assert t["action"] == "确认转写稿"
        d = c.get(f"/api/interviews/{iid}").json()
        assert "资产梳理" in d["transcript"] and d["contributed"]["items"] == 0
        assert c.post(f"/api/interviews/{iid}/return").json()["status"] == "scheduled"   # 退回清空
        assert c.post(f"/api/interviews/{iid}/confirm").status_code == 409
        assert c.post(f"/api/interviews/{iid}/transcript", json={"text": "先做资产梳理，再定级。"}).status_code == 200
        r = c.post(f"/api/interviews/{iid}/confirm")
        assert r.status_code == 200, r.text
        up = r.json()["upload_id"]
        assert c.get(f"/api/interviews/{iid}").json()["contributed"]["items"] == 1
    with SessionLocal() as db:
        x = db.get(ExtractionInterview, iid)
        assert x.status == "confirmed" and x.transcript == ""
        assert db.get(KbUpload, up).filename.startswith("萃取访谈-")
        logs = [a.detail for a in db.scalars(select(AuditLog).where(AuditLog.action.like("b49.interview.%")))]
        assert logs and not any("资产梳理" in str(d) for d in logs)
    monkeypatch.setattr(get_settings(), "silent_mining", False)
    with logged_in_client(app, vet) as c:
        assert c.get(f"/api/interviews/{iid}").status_code == 404


def test_cli_interview_plan(on, capsys):
    from app import cli
    assert cli.main(["interview-plan"]) == 0
    assert "萃取访谈：" in capsys.readouterr().out
