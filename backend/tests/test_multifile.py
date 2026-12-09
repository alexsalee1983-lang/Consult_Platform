"""五期 A61 多文件交付件：SOC D6 制度包按文件基线建“本次文件清单”（触发条件预填、默认保留的只进对照），
逐份起草（每份一次模型调用，平台编号），三张程序表，跨文件核对出卡，增减文件记定制项、项目经理确认后生效，
导出全部（后台 zip 经 storage），成员隔离（非成员 404）、不是多文件交付件 404，删除项目连清单一起删。"""
import io
import zipfile

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Confirmation, Customization, DeliverableFile, Project, User
from app.project import deliverables, multifile, runs
from app.services import guard, jobs, storage

from .conftest import create_user, logged_in_client
from .test_runs import _new_project, model  # noqa: F401  模拟模型夹具

D6_REPLY = ("## 总则\n1. 为规范安全运营工作，制定本办法 [推断]。\n第二条 本办法适用于 BANK-A 安全运营中心 [O-01]。\n\n"
            "## 职责\n值守交接留书面记录 [O-01]。\n\n## 配套表单\n《交接班检查表》\n\n## 对应差距\n夜间无人值守")


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "manager"})
    c = logged_in_client(app, user)
    yield code, c, user
    c.__exit__(None, None, None)


def _work() -> None:
    with SessionLocal() as db:
        while jobs.run_once(db, "test-worker", kinds=[runs.JOB_KIND, multifile.JOB_DRAFT, multifile.JOB_EXPORT]):
            pass


def _start(code: str, username: str) -> dict:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == username))
        return multifile.start(db, u, p, "D6")


def _file_calls(m) -> list[str]:
    return [r["messages"][-1]["content"] for r in m.requests if "本次只起草" in r["messages"][-1]["content"]]


def test_trigger_rules():
    ctx = multifile.Context(d5="采用托管夜间初筛", scope="范围含漏洞管理", modules={"GFYL"}, target=3.0)
    assert multifile.hit("always", ctx) == "必出"
    assert multifile.hit({"d5": ["外包", "托管"]}, ctx) == "D5 方案含“托管”"
    assert multifile.hit({"scope": ["漏洞"]}, ctx) == "合同范围含“漏洞”"
    assert multifile.hit({"modules": ["GFYL"]}, ctx) == "选了 GFYL 模块"
    assert multifile.hit({"target_score": 4, "d5": ["威胁狩猎"]}, ctx) == ""
    assert multifile.hit({"target_score": 3}, ctx) == "发现平均目标分 ≥ 3"


def test_list_preview_from_baseline(proj):
    code, c, _ = proj
    r = c.get(f"/api/projects/{code}/deliverables/D6/files")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["built"] is False and body["component"] == "D6-C01" and body["baseline"] == "v0"
    files = {f["file_key"]: f for f in body["files"]}
    assert len(files) == 18
    assert files["SOC-F01"]["included"] is False and files["SOC-F01"]["reason"] == "客户已有，只引用"
    assert files["SOC-F02"]["included"] is True and files["SOC-F02"]["reason"] == "必出"
    assert files["SOC-F04"]["included"] is False and files["SOC-F04"]["reason"] == "D5 未定外包"
    assert body["count"] == 11
    assert c.get(f"/api/projects/{code}/deliverables/D4/files").status_code == 404     # 不是多文件交付件
    assert c.get(f"/api/projects/{code}/deliverables/D6/files/export/1").status_code == 404


def test_non_member_gets_404(proj):
    code, _, _ = proj
    other = create_user(("consultant",), {})
    with logged_in_client(app, other) as c2:
        assert c2.get(f"/api/projects/{code}/deliverables/D6/files").status_code == 404
        assert c2.post(f"/api/projects/{code}/deliverables/D6/files/export").status_code == 404


def test_draft_per_file_tables_and_audit(proj, model):  # noqa: F811
    code, c, user = proj
    model.replies["交付链第 6 步"] = D6_REPLY
    _work()                                                     # 共享库（CI PostgreSQL）先消化别的用例留下的任务
    model.requests.clear()
    out = _start(code, user[0])
    assert out["files"] == 11 and out["listed"] == 11
    _work()
    calls = _file_calls(model)
    assert len(calls) == 11                                     # 按份调用模型
    assert calls[0].startswith("任务：交付链第 6 步") and "《安全运营管理办法》" in calls[0]
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = deliverables.get_deliverable(db, p, "D6")
        titles = [s.title for s in d.sections]
        assert titles[0] == "安全运营管理办法" and titles[-3:] == ["配套表单", "新旧制度对照", "制度与差距映射"]
        assert "网络安全总体方针" not in titles and len(titles) == 14
        first = deliverables.get_version(d.sections[0]).body
        assert first.startswith("**第一章 总则**\n\n第一条 为规范安全运营工作")
        assert "第二条 本办法适用于" in first and "第三条 值守交接留书面记录" in first and "**第二章 职责**" in first
        assert "配套表单" not in first
        forms = deliverables.get_version(d.sections[-3]).body
        assert "交接班检查表" in forms and "值班交接记录" in forms and "外包月度考核表" not in forms
        compare = deliverables.get_version(d.sections[-2]).body
        assert "网络安全总体方针" in compare and "保留（引用）" in compare
        assert "夜间无人值守" in deliverables.get_version(d.sections[-1]).body
        rows = multifile.rows(db, p, "D6")
        assert {r.status for r in rows if r.included} == {"drafted"}
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action.like("deliverable.file%"))).all()
        assert logs and all("值守交接" not in str(x.detail) for x in logs)    # 审计不记原文
    again = _start(code, user[0])                          # 可重复执行：已起草的不重排
    assert again["files"] == 0


def test_blocked_file_output_reports_category_not_text(proj, model):  # noqa: F811
    """#693：逐份起草输出命中机密级，该份失败，错误只带命中类别不带原文。"""
    code, c, user = proj
    model.replies["交付链第 6 步"] = "## 总则" + chr(10) + "堡垒机 admin/Abc@12345 [O-01]"
    _work()
    _start(code, user[0])
    _work()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        errs = [r.error for r in multifile.rows(db, p, "D6") if r.status == "failed"]
    labels = guard.check("堡垒机 admin/Abc@12345").labels()
    assert errs and all(labels in e and "Abc@12345" not in e for e in errs)


def test_change_needs_pm_then_drafts_missing_master_card(proj, model):  # noqa: F811
    code, c, user = proj
    model.replies["交付链第 6 步"] = D6_REPLY
    _start(code, user[0])
    _work()
    r = c.post(f"/api/projects/{code}/deliverables/D6/files/change",
               json={"add": [{"title": "安全运营数据管理细则", "tier": "细则", "action": "新建"}]})
    assert r.status_code == 201, r.text
    assert r.json()["pending"][0]["title"] == "安全运营数据管理细则"
    assert c.post(f"/api/projects/{code}/deliverables/D6/files/change",
                  json={"add": [{"title": "安全运营管理办法"}]}).status_code == 409
    with SessionLocal() as db:
        item = db.scalar(select(Customization).where(Customization.source == multifile.SOURCE,
                                                     Customization.section_title == "安全运营数据管理细则"))
        card = db.get(Confirmation, item.card_id)
        assert item.status == "pending_pm" and card.kind == "定制项审批"
    assert c.post(f"/api/confirmations/{card.id}/resolve", json={"choice": "A"}).status_code == 200
    _work()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        row = db.scalar(select(DeliverableFile).where(DeliverableFile.project_id == p.id,
                                                      DeliverableFile.title == "安全运营数据管理细则"))
        assert row.included and row.origin == "custom" and row.status == "drafted" and row.master == ""
        d = deliverables.get_deliverable(db, p, "D6")
        assert "安全运营数据管理细则" in [s.title for s in d.sections]
        mm = db.scalar(select(Confirmation).where(Confirmation.project_id == p.id,
                                                  Confirmation.kind == multifile.MISSING_MASTER))
        assert mm is not None and mm.subject == f"D6:master:{row.file_key}"
    files = c.get(f"/api/projects/{code}/deliverables/D6/files").json()
    assert next(f for f in files["files"] if f["title"] == "安全运营数据管理细则")["custom"] is True


def test_cross_check_rules():
    def row(key, title, master="SOC-D6-办法"):
        return DeliverableFile(file_key=key, title=title, tier="办法", action="新建", included=True, master=master)
    dup = "安全运营中心应当每日核对检测规则的有效性并留存核对记录备查"
    rs = [row("A", "安全运营管理办法"), row("B", "网络安全事件管理办法"), row("C", "值班细则", master="")]
    bodies = {"A": f"第一条 一级事件应在 15 分钟内上报。\n\n第二条 {dup}",
              "B": f"第一条 一级事件应在 30 分钟内上报。\n\n第二条 {dup}\n\n第三条 按《客户采购管理办法》执行",
              "C": "第一条 按《安全运营管理办法》执行"}
    issues = multifile.cross_check("D6", rs, bodies)
    kinds = [(i.kind, i.subject.split(":")[1]) for i in issues]
    assert kinds[0] == (multifile.MISSING_MASTER, "master")
    assert (multifile.CONFLICT, "num") in kinds and (multifile.CONFLICT, "dup") in kinds
    refs = [i for i in issues if i.subject.split(":")[1] == "ref"]
    assert len(refs) == 1 and "客户采购管理办法" in refs[0].title       # 清单内的引用不算


def test_export_all_zip(proj, model, monkeypatch):  # noqa: F811
    code, c, user = proj
    objs: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "enabled", lambda: False)
    assert c.post(f"/api/projects/{code}/deliverables/D6/files/export").status_code == 503
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, ct="": objs.__setitem__(f"{area}:{key}", data))
    monkeypatch.setattr(storage, "get", lambda area, key: objs[f"{area}:{key}"])
    monkeypatch.setattr(storage, "stat", lambda area, key: True if f"{area}:{key}" in objs else None)  # A168 查客户/公司模板
    assert c.post(f"/api/projects/{code}/deliverables/D6/files/export").status_code == 409   # 还没起草
    model.replies["交付链第 6 步"] = D6_REPLY
    _start(code, user[0])
    _work()
    r = c.post(f"/api/projects/{code}/deliverables/D6/files/export")
    assert r.status_code == 202, r.text
    jid = r.json()["job_id"]
    assert c.get(f"/api/projects/{code}/deliverables/D6/files/export/{jid}/download").status_code == 409
    _work()
    assert c.get(f"/api/projects/{code}/deliverables/D6/files/export/{jid}").json()["status"] == "done"
    assert f"project:{code}/exports/D6-files-{jid}.zip" in objs
    r = c.get(f"/api/projects/{code}/deliverables/D6/files/export/{jid}/download")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "%E2%91%AF" in r.headers["content-disposition"] and "-D6-" not in r.headers["content-disposition"]  # ⑯，#920
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert len([n for n in names if n.endswith(".docx")]) == 12 and "清单.txt" in names
    assert any("安全运营管理办法" in n and n.endswith("-草稿.docx") for n in names)
    listing = zipfile.ZipFile(io.BytesIO(r.content)).read("清单.txt").decode()
    assert "不出：" in listing and "D5 未定外包" in listing


def test_project_delete_removes_files(proj, model):  # noqa: F811
    code, _, user = proj
    model.replies["交付链第 6 步"] = D6_REPLY
    _start(code, user[0])
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert multifile.delete_for_project(db, p.id) == 18
        db.commit()
        assert multifile.rows(db, p, "D6") == []
