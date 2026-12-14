"""六期 A116 D6 制度包清单页：来源 / 状态 / 批注数 / 四件套；从制度库加、删要理由、改名；超合同份数自动起变更单候选；
导入客户批注 Word → Agent 后台按批注回改（经 agents/call.py → 网关），与其他交付件冲突的批注留人定；严格档拒收；非成员 404。"""
import io
import docx
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, ChangeOrder, ContractCard, Customization, DeliverableFile, Project, User
from app.project import deliverables, multifile, policy_pack, runs
from app.services import jobs

from .conftest import create_user, logged_in_client
from .test_runs import _new_project, model  # noqa: F401  模拟模型夹具

D6_REPLY = ("## 总则\n为规范安全运营工作，制定本办法。\n\n## 职责\n值守交接留书面记录。\n\n## 配套表单\n《交接班检查表》")
REVISED = ("## 总则\n为规范安全运营工作，制定本办法。\n\n## 职责\n值守交接留书面记录，交接在 15 分钟内完成。\n\n"
           "## 流程图\n告警→研判→处置。\n\n## 配套表单\n《交接班检查表》")
FIRST = "安全运营管理办法"


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "manager"})
    c = logged_in_client(app, user)
    yield code, c, user
    c.__exit__(None, None, None)


def _work() -> None:
    with SessionLocal() as db:
        while jobs.run_once(db, "test-worker", kinds=[runs.JOB_KIND, multifile.JOB_DRAFT, policy_pack.JOB_REVISE]):
            pass


def _draft(code: str, username: str, model) -> None:  # noqa: F811
    model.replies["交付链第 6 步"] = D6_REPLY
    _work()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == username))
        multifile.start(db, u, p, "D6")
    _work()


def _contract(code: str, text: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(ContractCard(project_id=p.id, version=1, basis_kind="contract", status="checked", created_by="t",
                            fields={"deliverables": {"value": text, "state": "verified"}}))
        db.commit()


def _write_d5(code: str, username: str, body: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == username))
        d = deliverables.require_deliverable(db, p, "D5")
        deliverables.set_outline(db, u, p, d, ["运营流程"])
        deliverables.write_section(db, u, p, d, 1, body)


def _seq(code: str, title: str) -> int:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return next(r.section_seq for r in multifile.rows(db, p, "D6") if r.title == title)


def _comment_docx(items: list[tuple[str, list[str]]]) -> bytes:
    """[(章标题“序号　标题”, [批注…])]：每条批注批在该章下一段上。"""
    d = docx.Document()
    for head, notes in items:
        d.add_heading(head, 1)
        for n in notes:
            p = d.add_paragraph("第一条 为规范安全运营工作，制定本办法。")
            d.add_comment(p.runs, text=n, author="客户")
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def test_contract_limit_parse():
    assert policy_pack.contract_limit("现状报告；制度文件 3 份及表单；培训 1 次") == 3
    assert policy_pack.contract_limit("制度三份") == 3
    assert policy_pack.contract_limit("管理制度十二份") == 12
    assert policy_pack.contract_limit("培训 1 次") is None


def test_four_piece_rule():
    f = DeliverableFile(tier="办法", meta={"forms": ["交接班检查表"]})
    assert policy_pack.four_piece(f, "") is None
    r = policy_pack.four_piece(f, "**第一章 职责**\n\n第一条 RACI 见附表。")
    assert r == {"required": True, "missing": ["流程图", "度量指标"], "ok": False}
    g = DeliverableFile(tier="规程", meta={})
    assert policy_pack.four_piece(g, "第一条 处置。") == {
        "required": False, "missing": ["流程图", "RACI 矩阵", "表单清单", "度量指标"], "ok": True}


def test_view_sources_status_library(proj, model):  # noqa: F811
    code, c, user = proj
    _draft(code, user[0], model)
    r = c.get(f"/api/projects/{code}/policy-pack")
    assert r.status_code == 200, r.text
    body = r.json()
    files = {f["title"]: f for f in body["files"]}
    assert len(files) == 11 and files[FIRST]["status_name"] == "草稿"
    assert files[FIRST]["source"].startswith("制度库")
    assert files[FIRST]["comments"] == {"total": 0, "revised": 0, "conflict": 0}
    fp = files[FIRST]["four_piece"]
    assert fp["required"] is True and fp["ok"] is False and "表单清单" not in fp["missing"]
    assert any(x["file_key"] == "SOC-F04" for x in body["library"])        # 条件未命中的基线文件可从制度库加
    assert body["contract"] == {"limit": None, "count": 11, "over": False, "change_order": None, "text": ""}
    assert c.get(f"/api/projects/{code}/policy-pack").status_code == 200


def test_non_member_404_and_strict_refused(proj):
    code, _, _ = proj
    other = create_user(("consultant",), {})
    with logged_in_client(app, other) as c2:
        assert c2.get(f"/api/projects/{code}/policy-pack").status_code == 404
        assert c2.post(f"/api/projects/{code}/policy-pack/add", json={"file_key": "SOC-F04"}).status_code == 404
    strict = _new_project("strict")
    u = create_user(("consultant",), {strict: "manager"})
    with logged_in_client(app, u) as c3:
        r = c3.post(f"/api/projects/{strict}/policy-pack/comments",
                    files={"file": ("x.docx", _comment_docx([("1　安全运营管理办法", ["改一下"])]))})
        assert r.status_code == 422 and "严格保护" in r.json()["detail"]


def test_add_from_library_over_contract_makes_change_order(proj, model):  # noqa: F811
    code, c, user = proj
    _draft(code, user[0], model)
    _contract(code, "现状评估报告；制度文件 11 份及表单")
    assert c.get(f"/api/projects/{code}/policy-pack").json()["contract"]["over"] is False
    r = c.post(f"/api/projects/{code}/policy-pack/add", json={"file_key": "SOC-F04"})
    assert r.status_code == 201, r.text
    st = r.json()["contract"]
    assert st["over"] is True and st["count"] == 12 and st["limit"] == 11 and st["change_order"]
    assert c.post(f"/api/projects/{code}/policy-pack/add", json={"file_key": "NOPE"}).status_code == 404
    r2 = c.post(f"/api/projects/{code}/policy-pack/add", json={"title": "安全运营数据管理细则", "tier": "细则"})
    assert r2.status_code == 201 and r2.json()["contract"]["count"] == 13
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        orders = db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == p.id,
                                                      ChangeOrder.source == policy_pack.CO_SOURCE)).all()
        assert len(orders) == 1 and "13 份" in orders[0].request and orders[0].affects == ["D6"]
    body = c.get(f"/api/projects/{code}/policy-pack").json()
    assert len(body["pending"]) == 2 and "超出合同约定 11 份" in body["contract"]["text"]


def test_remove_needs_reason_and_rename(proj, model):  # noqa: F811
    code, c, user = proj
    _draft(code, user[0], model)
    files = {f["title"]: f for f in c.get(f"/api/projects/{code}/policy-pack").json()["files"]}
    fid = files[FIRST]["id"]
    assert c.post(f"/api/projects/{code}/policy-pack/files/{fid}/remove", json={"reason": " "}).status_code == 422
    r = c.post(f"/api/projects/{code}/policy-pack/files/{fid}/remove", json={"reason": "客户已有同名制度，本期不改"})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        item = db.get(Customization, r.json()["items"][0]["id"])
        assert item.action == "remove" and item.text.endswith("理由：客户已有同名制度，本期不改")
        assert item.status == "pending_pm"
    other = next(t for t in files if t != FIRST)
    assert c.post(f"/api/projects/{code}/policy-pack/files/{fid}/rename", json={"title": other}).status_code == 409
    r = c.post(f"/api/projects/{code}/policy-pack/files/{fid}/rename", json={"title": "《安全运营总体管理办法》"})
    assert r.status_code == 200 and r.json()["title"] == "安全运营总体管理办法"
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        f = db.get(DeliverableFile, fid)
        d = deliverables.get_deliverable(db, p, "D6")
        assert deliverables.get_section(d, f.section_seq).title == "安全运营总体管理办法"
    assert c.post(f"/api/projects/{code}/policy-pack/files/999999/rename", json={"title": "x"}).status_code == 404


def test_import_comments_revise_conflict_and_decide(proj, model):  # noqa: F811
    code, c, user = proj
    _draft(code, user[0], model)
    _write_d5(code, user[0], "告警处置时限为 30 分钟，超时升级。")
    seq = _seq(code, FIRST)
    data = _comment_docx([(f"{seq}　{FIRST}", ["交接要写明完成时限", "告警处置时限改为 2 小时"]),
                          ("99　不在清单里的文件", ["这条挂不上"])])
    model.replies = {"按客户批注回改": REVISED, **model.replies}
    model.requests.clear()
    r = c.post(f"/api/projects/{code}/policy-pack/comments", files={"file": ("pz.docx", data)})
    assert r.status_code == 202, r.text
    assert r.json() == {"comments": 3, "unmatched": 1, "files": 1, "queued": 1, "conflicts": 1}
    _work()
    calls = [x["messages"][-1]["content"] for x in model.requests if "按客户批注回改" in x["messages"][-1]["content"]]
    assert len(calls) == 1 and "交接要写明完成时限" in calls[0] and "告警处置时限改为" not in calls[0]
    f = next(x for x in c.get(f"/api/projects/{code}/policy-pack").json()["files"] if x["title"] == FIRST)
    assert f["status"] == "revised" and f["status_name"] == "按批注回改待你审"
    assert f["comments"] == {"total": 2, "revised": 1, "conflict": 1}
    clash = f["conflicts"][0]
    assert clash["conflict"]["deliverable"] == "D5" and clash["conflict"]["current"] == "30 分钟"
    assert f["four_piece"]["missing"] == ["RACI 矩阵", "度量指标"]           # 回改稿补了流程图
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = deliverables.get_deliverable(db, p, "D6")
        v = deliverables.get_version(deliverables.get_section(d, seq))
        assert "15 分钟内完成" in v.body and v.body.startswith("**第一章 总则**")
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action.like("policy_pack.%"))).all()
        assert logs and all("交接要写明" not in str(x.detail) and "2 小时" not in str(x.detail) for x in logs)
    fid = f["id"]
    assert c.post(f"/api/projects/{code}/policy-pack/files/{fid}/mark", json={"state": "reviewed"}).status_code == 409
    bad = c.post(f"/api/projects/{code}/policy-pack/files/{fid}/comments/NOPE/decide", json={"choice": "keep"})
    assert bad.status_code == 404
    r = c.post(f"/api/projects/{code}/policy-pack/files/{fid}/comments/{clash['id']}/decide", json={"choice": "client"})
    assert r.status_code == 200 and r.json()["sync"] == "D5" and r.json()["state"] == "revising"
    _work()
    f = next(x for x in c.get(f"/api/projects/{code}/policy-pack").json()["files"] if x["id"] == fid)
    assert f["comments"] == {"total": 2, "revised": 2, "conflict": 0}
    r = c.post(f"/api/projects/{code}/policy-pack/files/{fid}/mark", json={"state": "reviewed"})
    assert r.status_code == 200 and r.json()["status"] == "reviewed"
    r = c.post(f"/api/projects/{code}/policy-pack/files/{fid}/mark", json={"state": "client_ok"})
    assert r.status_code == 200 and r.json()["status"] == "client_ok"
    again = c.post(f"/api/projects/{code}/policy-pack/comments", files={"file": ("pz.docx", data)})
    assert again.json()["files"] == 0                                        # 同一份批注稿重复导入不重复挂


def test_import_comments_rejects_bad_input(proj, model):  # noqa: F811
    code, c, user = proj
    _draft(code, user[0], model)
    assert c.post(f"/api/projects/{code}/policy-pack/comments").status_code == 422
    assert c.post(f"/api/projects/{code}/policy-pack/comments",
                  files={"file": ("x.docx", b"not a docx")}).status_code == 422
    empty = io.BytesIO()
    docx.Document().save(empty)
    r = c.post(f"/api/projects/{code}/policy-pack/comments", files={"file": ("x.docx", empty.getvalue())})
    assert r.status_code == 422 and "没有批注" in r.json()["detail"]
    seq = _seq(code, FIRST)
    secret = _comment_docx([(f"{seq}　{FIRST}", ["口令改为 Admin@123456，服务器 10.1.2.3"])])
    r = c.post(f"/api/projects/{code}/policy-pack/comments", files={"file": ("x.docx", secret)})
    assert r.status_code == 422 and "机密级" in r.json()["detail"] and "Admin" not in r.json()["detail"]


def test_revise_blocked_output_marks_failed(proj, model):  # noqa: F811
    code, c, user = proj
    _draft(code, user[0], model)
    seq = _seq(code, FIRST)
    model.replies = {"按客户批注回改": "## 总则\n管理员口令：Admin@123456，服务器 10.1.2.3。", **model.replies}
    r = c.post(f"/api/projects/{code}/policy-pack/comments",
               files={"file": ("pz.docx", _comment_docx([(f"{seq}　{FIRST}", ["交接要写明完成时限"])]))})
    assert r.status_code == 202
    _work()
    f = next(x for x in c.get(f"/api/projects/{code}/policy-pack").json()["files"] if x["title"] == FIRST)
    assert f["status"] == "failed" and f["status_name"] == "按批注回改失败"


def test_view_before_build_is_preview_without_writes(proj):
    code, c, _ = proj
    body = c.get(f"/api/projects/{code}/policy-pack").json()
    assert body["built"] is False and len(body["files"]) == 11 and all(f["id"] is None for f in body["files"])
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert multifile.rows(db, p, "D6") == []
    gap = c.get(f"/api/projects/{code}/policy-pack")
    assert gap.status_code == 200


def test_keep_decision_and_guarded_inputs(proj, model):  # noqa: F811
    code, c, user = proj
    _draft(code, user[0], model)
    _write_d5(code, user[0], "告警处置时限为 30 分钟。")
    seq = _seq(code, FIRST)
    r = c.post(f"/api/projects/{code}/policy-pack/comments",
               files={"file": ("pz.docx", _comment_docx([(f"{seq}　{FIRST}", ["告警处置时限改为 2 小时"])]))})
    assert r.json()["queued"] == 0 and r.json()["conflicts"] == 1
    f = next(x for x in c.get(f"/api/projects/{code}/policy-pack").json()["files"] if x["title"] == FIRST)
    assert f["status_name"] == "批注待你定"
    assert c.post(f"/api/projects/{code}/policy-pack/files/{f['id']}/mark", json={"state": "client_ok"}).status_code == 409
    cid = f["conflicts"][0]["id"]
    r = c.post(f"/api/projects/{code}/policy-pack/files/{f['id']}/comments/{cid}/decide", json={"choice": "keep"})
    assert r.status_code == 200 and r.json()["state"] == "kept" and r.json()["sync"] is None
    assert c.post(f"/api/projects/{code}/policy-pack/files/999999/mark", json={"state": "reviewed"}).status_code == 404
    secret = "管理员口令：Admin@123456"
    r = c.post(f"/api/projects/{code}/policy-pack/files/{f['id']}/remove", json={"reason": secret})
    assert r.status_code == 422 and "Admin" not in r.json()["detail"]
    r = c.post(f"/api/projects/{code}/policy-pack/files/{f['id']}/rename", json={"title": "服务器 10.1.2.3 管理办法"})
    assert r.status_code == 422 and "10.1.2.3" not in r.json()["detail"]
    assert c.post(f"/api/projects/{code}/policy-pack/files/{f['id']}/rename", json={"title": " "}).status_code == 422
    assert c.post(f"/api/projects/{code}/policy-pack/add", json={"title": FIRST}).status_code == 409


def test_summary_for_consumers(proj, model):  # noqa: F811
    code, _, user = proj
    _draft(code, user[0], model)
    _contract(code, "制度文件 3 份")
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        s = policy_pack.summary(db, p)
    assert s["files"] == 11 and s["comments"] == 0 and s["contract"]["over"] is True and s["contract"]["limit"] == 3
