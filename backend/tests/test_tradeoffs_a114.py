"""六期 A114：⑭ 方案取舍（问答型）——已知约束 → Agent 逐题给 2～3 个选项与利弊并标推荐 → 人选并写一句理由
→ D5 测算 / D6 制度清单 / D7 项目包影响预览（不落库）。验收表第 22 行。只用虚拟数据。"""
import pytest
from sqlalchemy import select

from app.agents import call
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Confirmation, Customization, Job, Meeting, MeetingItem, Project
from app.project import tradeoffs as tr
from app.services import gateway, jobs

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project

BUDGET = "年度安全预算不超过 80 万元（虚拟）"


@pytest.fixture()
def proj():
    code = _new_project()
    c = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    return code, c


def _seed(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        m = Meeting(project_id=p.id, kind="kickoff", status="confirmed", created_by="t")
        db.add(m)
        db.flush()
        db.add_all([
            MeetingItem(meeting_id=m.id, category="F", key="focus", label="关注重点与痛点", suggested="", source="待补",
                        result="change", value=BUDGET),
            MeetingItem(meeting_id=m.id, category="B", key="start", label="开工日与周期", suggested="12 周",
                        source="合同要点卡", result="confirm"),
            MeetingItem(meeting_id=m.id, category="F", key="success", label="成功标准", suggested="", source="待补",
                        result="pending"),
            MeetingItem(meeting_id=m.id, category="C", key="daily_contact", label="日常接口人", suggested="信息科技部",
                        source="待补", result="confirm"),                     # 接口人不是约束，不列
        ])
        open_m = Meeting(project_id=p.id, kind="midterm", status="open", created_by="t")   # 未确认的会不算
        db.add(open_m)
        db.flush()
        db.add(MeetingItem(meeting_id=open_m.id, category="F", key="focus", label="关注重点", suggested="未确认的约束",
                           source="待补", result="confirm"))
        db.add(Customization(project_id=p.id, source="chat", kind="wording", text="不使用“整改”一词，统一称“优化”",
                             status="active", created_by="t"))
        db.add(Customization(project_id=p.id, source="chat", kind="wording", text="已撤回的定制项",
                             status="withdrawn", created_by="t"))
        db.add(Confirmation(project_id=p.id, kind="范围确认", title="SOC 是否含两家分行", agent="t", status="resolved",
                            choice="A", resolution="选 A：含两家分行", options=[{"key": "A", "text": "含两家分行"}]))
        db.commit()


def _question(title: str, n: int = 3) -> dict:
    opts = [{"text": f"方案{k}：自建 SOC 一期（虚拟）", "pros": f"{k} 的好处", "cons": f"{k} 的代价",
             "impact": {"D5": f"{k} 测算口径", "D6": f"{k} 新增制度", "D7": f"{k} 项目包"}} for k in "ABCD"[:n]]
    return {"title": title, "options": opts, "recommendation": "A", "reason": "预算约束下 A 最稳妥"}


def _generate(code: str, c, monkeypatch, out: dict, seen: list[str] | None = None) -> None:
    def fake(db, agent, message, **kw):
        assert agent == tr.AGENT and kw["project"] is not None and kw["parse"] is call.json_object
        if seen is not None:
            seen.append(message)
        return call.Result(gateway.Completion(text="{}", model="m", demo=False), out, "v", "standard")
    monkeypatch.setattr(tr.call, "call", fake)
    r = c.post(f"/api/projects/{code}/tradeoffs/generate")
    assert r.status_code == 202, r.text
    with SessionLocal() as db:
        job = db.scalars(select(Job).where(Job.kind == tr.JOB_KIND, Job.project_code == code)
                         .order_by(Job.id.desc())).first()
        jobs.run(db, job)


def test_constraints_from_confirmed_meetings_customizations_and_decisions(proj):
    code, c = proj
    _seed(code)
    v = c.get(f"/api/projects/{code}/tradeoffs").json()
    texts = {x["value"] for x in v["constraints"]}
    sources = {x["source"] for x in v["constraints"]}
    assert BUDGET in texts and "12 周" in texts and "含两家分行" in "".join(texts)
    assert "不使用“整改”一词，统一称“优化”" in texts
    assert "未确认的约束" not in texts and "已撤回的定制项" not in texts and "信息科技部" not in texts
    assert {"启动会回流", "定制项", "决定记录"} <= sources
    assert any(x["pending"] for x in v["constraints"])                    # 待定项照列，标待定
    assert v["questions"] == [] and v["job"]["status"] == ""


def test_agent_questions_become_tradeoff_cards_with_pros_cons(proj, monkeypatch):
    code, c = proj
    _seed(code)
    seen: list[str] = []
    out = {"questions": [_question("SOC 自建还是托管", 4), _question("只有一个选项", 1),
                         _question("管理口令 password=Abc12345! 是否保留"),            # 命中机密级检测：整题丢弃
                         "坏数据"]}
    _generate(code, c, monkeypatch, out, seen)
    assert BUDGET in seen[0]
    v = c.get(f"/api/projects/{code}/tradeoffs").json()
    assert v["job"]["status"] == "done"
    assert [q["title"] for q in v["questions"]] == ["SOC 自建还是托管"]
    q = v["questions"][0]
    assert [o["key"] for o in q["options"]] == ["A", "B", "C"]                # 最多 3 个
    assert q["options"][1]["pros"] == "B 的好处" and q["options"][1]["cons"] == "B 的代价"
    assert q["recommendation"] == "A" and q["status"] == "open"
    with SessionLocal() as db:
        card = db.get(Confirmation, q["id"])
        assert card.kind == "方案取舍" and card.deliverable_code == "D5" and card.agent_code == tr.AGENT
        for a in db.scalars(select(AuditLog).where(AuditLog.action.like("tradeoff.%"), AuditLog.project_code == code)):
            assert "80 万" not in (a.detail or "") and "SOC" not in (a.detail or "")
    _generate(code, c, monkeypatch, out)                                    # 重跑不重复发同题
    assert len(c.get(f"/api/projects/{code}/tradeoffs").json()["questions"]) == 1


def test_preview_does_not_persist_then_choose_with_reason(proj, monkeypatch):
    code, c = proj
    _generate(code, c, monkeypatch, {"questions": [_question("SOC 自建还是托管")]})
    q = c.get(f"/api/projects/{code}/tradeoffs").json()["questions"][0]
    p = c.get(f"/api/projects/{code}/tradeoffs/{q['id']}/preview", params={"choice": "B"})
    assert p.status_code == 200, p.text
    assert p.json()["impact"] == {"D5": "B 测算口径", "D6": "B 新增制度", "D7": "B 项目包"}
    assert c.get(f"/api/projects/{code}/tradeoffs/{q['id']}/preview", params={"choice": "Z"}).status_code == 422
    assert c.get(f"/api/projects/{code}/tradeoffs").json()["questions"][0]["status"] == "open"   # 预览不落库

    url = f"/api/projects/{code}/tradeoffs/{q['id']}"
    assert c.post(url, json={"choice": "B"}).status_code == 422                 # 不选推荐须写理由
    assert c.post(url, json={"choice": "B", "reason": "长" * 201}).status_code == 422
    assert c.post(url, json={"choice": "B", "reason": "管理口令 password=Abc12345!"}).status_code == 422
    r = c.post(url, json={"choice": "B", "reason": "客户人力不足，托管更现实"})
    assert r.status_code == 200, r.text
    v = c.get(f"/api/projects/{code}/tradeoffs").json()
    assert v["questions"][0]["status"] == "resolved" and v["questions"][0]["choice"] == "B"
    assert v["decided"] == [{"id": q["id"], "title": "SOC 自建还是托管", "choice": "B",
                             "option": "方案B：自建 SOC 一期（虚拟）", "reason": "客户人力不足，托管更现实",
                             "impact": {"D5": "B 测算口径", "D6": "B 新增制度", "D7": "B 项目包"}}]
    assert c.post(url, json={"choice": "A"}).status_code == 409


def test_not_tradeoff_card_or_non_member(proj, monkeypatch):
    code, c = proj
    _seed(code)
    with SessionLocal() as db:
        cid = db.scalar(select(Confirmation.id).join(Project).where(Project.code == code,
                                                                    Confirmation.kind == "范围确认"))
    assert c.get(f"/api/projects/{code}/tradeoffs/{cid}/preview", params={"choice": "A"}).status_code == 404
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{code}/tradeoffs").status_code == 404
    assert other.post(f"/api/projects/{code}/tradeoffs/generate").status_code == 404


def test_agent_failure_marks_job_failed(proj, monkeypatch):
    code, c = proj

    def boom(*a, **kw):
        raise call.OutputInvalid(gateway.Completion(text="x", model="m", demo=False))
    monkeypatch.setattr(tr.call, "call", boom)
    assert c.post(f"/api/projects/{code}/tradeoffs/generate").status_code == 202
    with SessionLocal() as db:
        job = db.scalars(select(Job).where(Job.kind == tr.JOB_KIND, Job.project_code == code)).one()
        jobs.run(db, job)
    v = c.get(f"/api/projects/{code}/tradeoffs").json()
    assert v["job"]["status"] == "failed" and v["questions"] == []
