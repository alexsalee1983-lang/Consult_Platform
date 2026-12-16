"""六期 A223（#1522）项目口径：客户意见、敏感措辞两类，起草时注入、审阅栏程序比对提示。

- 两类口径增删改（手工维护；会议回流 A222 经 voice.add(source="会议")）；同类同说法重复 409。
- 起草上下文（consistency.prompt_block）含口径摘要，D1、D3 起草也给；术语表整表重算不删口径。
- 审阅栏 voice-check：段落命中敏感措辞或客户意见的冲突说法，返回章节与位置，不调模型。
- 非成员 404；严格保护项目只收占位符（真名、系统名 422）；机密级 422；审计不记口径原文。
"""
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Project, ProjectTerm
from app.project import consistency

from .conftest import create_user, logged_in_client
from .test_consistency import _write
from .test_quality import _new_project, team  # noqa: F401

SENSITIVE = {"kind": "avoid", "text": "严重失职", "hint": "履职存在不足"}
OPINION = {"kind": "opinion", "text": "客户不接受安全运营外包", "hint": "外包"}


def _project(db, code: str) -> Project:
    return db.scalar(select(Project).where(Project.code == code))


def test_crud_two_kinds(team):  # noqa: F811
    code, member, *_ = team
    url = f"/api/projects/{code}/voice"
    r = member.post(url, json=SENSITIVE)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert member.post(url, json=OPINION).status_code == 201
    assert member.post(url, json=SENSITIVE).status_code == 409                  # 同类同说法不重复
    assert member.post(url, json={"kind": "term", "text": "x"}).status_code == 422
    items = member.get(url).json()["items"]
    assert {(i["kind"], i["kind_label"]) for i in items} == {("avoid", "敏感措辞"), ("opinion", "客户意见")}
    r = member.put(f"{url}/{sid}", json={"text": "严重失职", "hint": "管理有待加强"})
    assert r.status_code == 200 and r.json()["hint"] == "管理有待加强"
    assert member.delete(f"{url}/{sid}").status_code == 204
    assert [i["kind"] for i in member.get(url).json()["items"]] == ["opinion"]
    assert member.delete(f"{url}/{sid}").status_code == 404
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                 AuditLog.action.like("project.voice_%"))).all()
        assert {x.action for x in logs} >= {"project.voice_add", "project.voice_update", "project.voice_delete"}
        assert all("失职" not in str(x.detail) and "外包" not in str(x.detail) for x in logs)   # 审计不记原文


def test_prompt_block_has_voice_and_build_keeps_it(team):  # noqa: F811
    code, member, *_ = team
    assert member.post(f"/api/projects/{code}/voice", json=SENSITIVE).status_code == 201
    assert member.post(f"/api/projects/{code}/voice", json=OPINION).status_code == 201
    _write(member, code, "D3", ["安全运营中心（简称SOC）现有值班人员 6 人 [O-01]。"])
    with SessionLocal() as db:
        p = _project(db, code)
        consistency.build(db, p)                                                  # 整表重算只动术语与数字
        db.commit()
        kinds = {t.kind for t in db.scalars(select(ProjectTerm).where(ProjectTerm.project_id == p.id))}
        assert {"opinion", "avoid", "term", "number"} <= kinds
        assert all(t.kind in ("term", "number") for t in consistency.table(db, p))
        block = consistency.prompt_block(db, p, "D6")
        assert "术语表" in block and "项目口径" in block
        assert "严重失职" in block and "履职存在不足" in block and "客户不接受安全运营外包" in block
        assert "项目口径" in consistency.prompt_block(db, p, "D1")               # D1、D3 起草也给口径


def test_voice_check_hits_with_position(team):  # noqa: F811
    code, member, *_ = team
    assert member.post(f"/api/projects/{code}/voice", json=SENSITIVE).status_code == 201
    assert member.post(f"/api/projects/{code}/voice", json=OPINION).status_code == 201
    _write(member, code, "D4", ["现状良好。", "值班安排存在严重失职，建议引入外包团队。"])
    r = member.get(f"/api/projects/{code}/deliverables/D4/voice-check")
    assert r.status_code == 200, r.text
    hits = r.json()["hits"]
    got = {(h["seq"], h["kind"], h["phrase"]) for h in hits}
    assert got == {(2, "avoid", "严重失职"), (2, "opinion", "外包")}
    s = next(h for h in hits if h["kind"] == "avoid")
    assert s["suggest"] == "履职存在不足" and s["pos"] >= 0 and s["length"] == 4
    assert "替换" in s["message"]
    assert member.get(f"/api/projects/{code}/deliverables/D9/voice-check").status_code == 404


def test_non_member_404(team):  # noqa: F811
    code, *_ = team
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    try:
        assert outsider.get(f"/api/projects/{code}/voice").status_code == 404
        assert outsider.post(f"/api/projects/{code}/voice", json=SENSITIVE).status_code == 404
        assert outsider.get(f"/api/projects/{code}/deliverables/D4/voice-check").status_code == 404
    finally:
        outsider.__exit__(None, None, None)


def test_strict_project_placeholders_only_and_guard():
    code = _new_project("strict")
    c = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    try:
        url = f"/api/projects/{code}/voice"
        assert c.post(url, json={"kind": "opinion", "text": "张经理不同意外包", "hint": ""}).status_code == 422
        assert c.post(url, json={"kind": "opinion", "text": "【客户负责人】不同意外包", "hint": "外包"}).status_code == 201
        assert c.post(url, json={"kind": "avoid", "text": "口令 Admin@123", "hint": ""}).status_code == 422
    finally:
        c.__exit__(None, None, None)


def test_kinds_fit_column():
    """kind 列 String(8)：PostgreSQL 会拒收超长值，SQLite 不查，所以单独锁住。"""
    from app.models import ProjectTerm
    from app.project import voice
    width = ProjectTerm.__table__.c.kind.type.length
    assert all(len(k) <= width for k in voice.KINDS)
