"""六期 A108：⑦ 资料与自评回收——资料清单台账五种状态、批量拖入按隐藏编号 / 文件名挂项、guard 拦截退回、
A104 授权关口与严格档整批拒绝、人工改状态、审计不记原文、项目删除连带清理。"""
import json
import secrets

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.permissions import PROJECT_LEAD
from app.main import app
from app.models import AuditLog, MaterialReceipt, Project
from app.project import materials
from app.services import storage

from .conftest import create_user, logged_in_client

SECRET = "防火墙管理口令 Abc@12345，核心交换机 10.1.20.1"


def _new_project(tier: str = "standard") -> str:
    code = f"MAT-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        db.add(Project(code=code, service="SOC 运营体系设计", industry="银行", tier=tier))
        db.commit()
    return code


@pytest.fixture()
def proj():
    code = _new_project()
    c = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    yield code, c
    c.__exit__(None, None, None)


@pytest.fixture()
def s3(monkeypatch):
    box: dict = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda _area, key, data, _ct="": box.setdefault(key, data))
    monkeypatch.setattr(storage, "delete", lambda _area, key: box.pop(key, None))
    return box


def _up(c, code, *files: tuple[str, str]):
    return c.post(f"/api/projects/{code}/materials/intake",
                  files=[("files", (n, body.encode(), "text/plain")) for n, body in files])


def _item(ledger: dict, code: str) -> dict:
    return next(x for x in ledger["items"] if x["code"] == code)


def test_match_by_hidden_code_then_name():
    its = [materials.Item("M-01", "组织架构与安全岗位职责文件", "安全负责人", True),
           materials.Item("M-02", "安全运营相关制度与流程清单", "安全负责人", True),
           materials.Item(materials.material_code("资产"), "资产", "IT运维", False)]
    assert materials.match("m-02_随便起的名字.docx", its).code == "M-02"            # 隐藏编号优先、不分大小写
    assert materials.match("BANK-A 组织架构与安全岗位职责文件（2026版）.pdf", its).code == "M-01"
    assert materials.match("制度与流程清单.xlsx", its).code == "M-02"                # 文件名是资料名的一部分
    assert materials.match("会议照片.txt", its) is None
    assert materials.match(f"{its[2].code} 附件.txt", its).code == its[2].code      # 派生编号同 A107 规则
    assert its[2].code.startswith("M-") and len(its[2].code) == 10


def test_ledger_lists_product_items_all_missing(proj):
    code, c = proj
    r = c.get(f"/api/projects/{code}/materials")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [x["code"] for x in body["items"]][:3] == ["M-01", "M-02", "M-03"]
    assert {x["status"] for x in body["items"]} == {"missing"} and body["items"][0]["status_name"] == "未提供"
    assert body["counts"]["missing"] == len(body["items"]) and body["refusal"] == ""
    assert body["required_open"] == sum(1 for x in body["items"] if x["required"])


def test_intake_blocked_by_guard_marks_item_returned(proj):
    code, c = proj
    r = _up(c, code, ("M-02 安全运营制度.txt", SECRET), ("会议照片说明.txt", SECRET))
    assert r.status_code == 200, r.text
    res = r.json()["results"]
    assert [x["result"] for x in res] == ["blocked", "blocked"]
    assert res[0]["item_code"] == "M-02" and res[0]["detail"]["blocked"] is True and res[1]["item_code"] == ""
    row = _item(r.json()["ledger"], "M-02")
    assert row["status"] == "blocked" and row["status_name"] == "被拦截退回" and row["blocked_count"] == 1
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "project.material_intake",
                                              AuditLog.project_code == code)).one()
        d = json.loads(a.detail)
        assert d["files"] == 2 and d["blocked"] == 2 and d["matched"] == 1
        assert "制度" not in a.detail and "Abc" not in a.detail                     # 审计不记文件名与原文


@pytest.mark.usefixtures("s3")
def test_intake_stores_links_and_manual_marks(proj):
    code, c = proj
    r = _up(c, code, ("组织架构与安全岗位职责文件.txt", "SOC 值班组织：安全运营中心下设监控组（虚拟）"),
            ("杂项说明.txt", "日志源按类别统计：防火墙、主机、数据库（虚拟）"))
    assert r.status_code == 200, r.text
    res, led = r.json()["results"], r.json()["ledger"]
    assert [x["result"] for x in res] == ["stored", "stored"]
    assert res[0]["item_code"] == "M-01" and res[0]["evidence_code"] == "D-01" and res[1]["item_code"] == ""
    assert _item(led, "M-01")["status"] == "stored" and _item(led, "M-01")["evidence_code"] == "D-01"
    assert led["unlinked"] == ["D-02"]
    ev = c.get(f"/api/projects/{code}/evidences/D-01").json()
    assert ev["title"] == "组织架构与安全岗位职责文件"                                  # 证据标题用清单项名

    dup = _up(c, code, ("M-01 副本.txt", "SOC 值班组织：安全运营中心下设监控组（虚拟）")).json()["results"][0]
    assert dup["result"] == "duplicate" and dup["status"] == 409

    assert c.put(f"/api/projects/{code}/materials/M-03", json={"status": "stored", "evidence_code": "D-02"}
                 ).json()["status"] == "stored"
    assert c.get(f"/api/projects/{code}/materials").json()["unlinked"] == []
    assert c.put(f"/api/projects/{code}/materials/M-03",
                 json={"status": "stored", "evidence_code": "D-09"}).status_code == 422
    assert c.put(f"/api/projects/{code}/materials/M-02", json={"status": "substitute"}).status_code == 422
    sub = c.put(f"/api/projects/{code}/materials/m-02", json={"status": "substitute", "note": "以制度目录替代全文"})
    assert sub.status_code == 200 and sub.json()["status_name"] == "替代 / 不适用"
    assert c.put(f"/api/projects/{code}/materials/M-02", json={"status": "substitute", "note": SECRET}
                 ).status_code == 422
    off = c.put(f"/api/projects/{code}/materials/M-02", json={"status": "offline", "note": "客户只给现场查看"})
    assert off.json()["status_name"] == "已收未传"
    assert c.put(f"/api/projects/{code}/materials/M-02", json={"status": "blocked"}).status_code == 422
    assert c.put(f"/api/projects/{code}/materials/M-99", json={"status": "offline"}).status_code == 404

    assert c.delete(f"/api/projects/{code}/evidences/D-02").status_code in (200, 204)
    assert _item(c.get(f"/api/projects/{code}/materials").json(), "M-03")["status"] == "missing"  # 资料删了回未提供


def test_intake_refused_before_authorization_and_strict():
    lead = logged_in_client(app, create_user((PROJECT_LEAD,)))
    code = f"MA-{secrets.token_hex(3).upper()}"
    assert lead.post("/api/projects", json={"code": code, "tier": "standard", "product": "SOC", "industry": "银行/金融",
                                            "intake": True}).status_code == 201
    assert lead.get(f"/api/projects/{code}/materials").json()["refusal"].startswith("授权书未签回")
    r = _up(lead, code, ("M-01.txt", "虚拟"))
    assert r.status_code == 422 and r.json()["detail"].startswith("授权书未签回")
    assert _up(lead, code).status_code == 422                                     # 没选文件
    lead.close()

    strict = _new_project("strict")
    c = logged_in_client(app, create_user(("consultant",), {strict: "member"}))
    assert c.get(f"/api/projects/{strict}/materials").json()["refusal"].startswith("严格保护")
    assert _up(c, strict, ("M-01.txt", "虚拟")).status_code == 422
    c.close()


def test_delete_for_project_clears_receipts(proj):
    code, c = proj
    _up(c, code, ("M-02.txt", SECRET))
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert materials.delete_for_project(db, p.id) == 1
        db.commit()
        assert db.scalar(select(MaterialReceipt).where(MaterialReceipt.project_id == p.id)) is None


# ---- 第二段：承诺日期、到期自动拟催收函、一键发接口人（只生成待发） ----

def _pid(code: str) -> int:
    with SessionLocal() as db:
        return db.scalar(select(Project.id).where(Project.code == code))


def _fake_agent(monkeypatch, text: str | Exception, seen: list[str] | None = None):
    from app.agents import call
    from app.services import gateway

    def fake(db, agent, message, **kw):
        if seen is not None:
            seen.append(message)
        assert agent == materials.AGENT and kw["project"] is not None
        if isinstance(text, Exception):
            raise text
        return call.Result(gateway.Completion(text=text, model="m", demo=False), None, "v", "standard")
    monkeypatch.setattr(materials.call, "call", fake)


def _run_chase_jobs(code: str) -> None:
    from app.models import Job
    from app.services import jobs
    with SessionLocal() as db:
        for job in db.scalars(select(Job).where(Job.kind == materials.CHASE_JOB, Job.project_code == code,
                                                Job.status == jobs.QUEUED)).all():
            jobs.run(db, job)


def test_due_date_set_and_cleared(proj):
    code, c = proj
    r = c.put(f"/api/projects/{code}/materials/M-01/due", json={"due_on": "2026-12-01"})
    assert r.status_code == 200, r.text
    assert r.json()["due_on"] == "2026-12-01"
    led = c.get(f"/api/projects/{code}/materials").json()
    assert _item(led, "M-01")["due_on"] == "2026-12-01" and _item(led, "M-01")["overdue"] is True
    assert led["overdue"] == 1 and led["chases"] == []
    assert c.put(f"/api/projects/{code}/materials/M-01/due", json={"due_on": None}).json()["due_on"] == ""
    assert c.put(f"/api/projects/{code}/materials/M-99/due", json={"due_on": "2026-12-01"}).status_code == 404
    assert c.put(f"/api/projects/{code}/materials/M-01/due", json={"due_on": "明天"}).status_code == 422


def test_overdue_scan_drafts_chase_then_one_click_ready(proj, monkeypatch):
    from datetime import date

    from app.models import Meeting, MeetingItem
    code, c = proj
    pid = _pid(code)
    with SessionLocal() as db:                                    # 启动会回流已确认：日常接口人（岗位）
        m = Meeting(project_id=pid, kind="kickoff", status="confirmed", created_by="t")
        db.add(m)
        db.flush()
        db.add(MeetingItem(meeting_id=m.id, category="C", key="daily_contact", label="日常接口人",
                           suggested="信息科技部安全管理岗", source="待补", result="confirm"))
        db.commit()
    for it, due in (("M-01", "2026-11-30"), ("M-02", "2026-12-20")):
        c.put(f"/api/projects/{code}/materials/{it}/due", json={"due_on": due})
    seen: list[str] = []
    _fake_agent(monkeypatch, "您好：组织架构与安全岗位职责文件已过承诺日期，烦请尽快提供。", seen)

    with SessionLocal() as db:
        made = materials.scan_chases(db, today=date(2026, 12, 6))
    assert code in made
    with SessionLocal() as db:
        assert code not in materials.scan_chases(db, today=date(2026, 12, 6))   # 已有未发的催收函不重复拟
    _run_chase_jobs(code)
    assert "组织架构与安全岗位职责文件" in seen[0] and "2026-11-30" in seen[0]
    assert "安全运营相关制度与流程清单" not in seen[0]                         # 未到期的不催
    ch = c.get(f"/api/projects/{code}/materials").json()["chases"][0]
    assert ch["status"] == "draft" and ch["status_name"] == "待审" and ch["items"] == ["M-01"]
    assert ch["recipient"] == "信息科技部安全管理岗" and ch["drafted_by"] == materials.AGENT
    assert "烦请尽快提供" in ch["body"]

    assert c.post(f"/api/projects/{code}/materials/chases/{ch['id']}/send", json={"body": SECRET}).status_code == 422
    r = c.post(f"/api/projects/{code}/materials/chases/{ch['id']}/send", json={"body": ch["body"] + "（顾问补充）"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ready" and r.json()["status_name"] == "待发" and r.json()["body"].endswith("（顾问补充）")
    assert c.post(f"/api/projects/{code}/materials/chases/{ch['id']}/send", json={}).status_code == 409
    with SessionLocal() as db:                                    # 固定发出时间，不依赖跑测试的日期
        from datetime import datetime, timezone
        db.get(materials.MaterialChase, ch["id"]).sent_at = datetime(2026, 12, 6, 9, tzinfo=timezone.utc)
        db.commit()
        assert code not in materials.scan_chases(db, today=date(2026, 12, 7))   # 刚发过，间隔内不再自动拟
        a = db.scalars(select(AuditLog).where(AuditLog.action == "project.material_chase_send",
                                              AuditLog.result == "allowed", AuditLog.project_code == code)).one()
        assert "烦请" not in a.detail and "信息科技部" not in a.detail         # 审计不记正文与接口人
    with SessionLocal() as db:
        assert code in materials.scan_chases(db, today=date(2026, 12, 10))


def test_manual_chase_falls_back_to_template(proj, monkeypatch):
    from app.services import gateway
    code, c = proj
    assert c.post(f"/api/projects/{code}/materials/chase").status_code == 409        # 没有到期项
    c.put(f"/api/projects/{code}/materials/M-03/due", json={"due_on": "2026-11-01"})
    _fake_agent(monkeypatch, gateway.GatewayError("模型不可用"))
    r = c.post(f"/api/projects/{code}/materials/chase")
    assert r.status_code == 202, r.text
    assert c.post(f"/api/projects/{code}/materials/chase").json()["id"] == r.json()["id"]   # 未审完不重复建
    _run_chase_jobs(code)
    ch = c.get(f"/api/projects/{code}/materials").json()["chases"][0]
    assert ch["status"] == "draft" and ch["drafted_by"] == "platform" and ch["recipient"] == "贵方接口人"
    assert "2026-11-01" in ch["body"] and "勿" in ch["body"]                # 模板：资料名、承诺日期、勿传口令提示

    _fake_agent(monkeypatch, SECRET)                                         # Agent 正文触发 guard 也回落模板
    with SessionLocal() as db:
        chase = db.get(materials.MaterialChase, ch["id"])
        chase.status = "drafting"
        db.commit()
        materials.draft_chase(db, chase.id, actor="platform")
        db.refresh(chase)
        assert chase.drafted_by == "platform" and "Abc" not in chase.body


def test_delete_for_project_clears_chases(proj, monkeypatch):
    code, c = proj
    c.put(f"/api/projects/{code}/materials/M-03/due", json={"due_on": "2026-11-01"})
    _fake_agent(monkeypatch, "催收函（虚拟）")
    assert c.post(f"/api/projects/{code}/materials/chase").status_code == 202
    with SessionLocal() as db:
        assert materials.delete_for_project(db, _pid(code)) == 2
        db.commit()
        assert db.scalar(select(materials.MaterialChase).where(materials.MaterialChase.project_id == _pid(code))) is None
