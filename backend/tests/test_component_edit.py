"""四期 A35③：按组件改稿——PPT 先选页再选元素、Excel 按行改发现并同步 Word / PPT（docs/交付链输入输出方案.md 第七节 9）。"""
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Finding, Project
from app.project import component_edit as ce
from app.project import deliverables as dsvc

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project
from .test_rework import _agent_write, _outline

PPT_BODY = """现状总体判断：值班制度已建立 [O-01]。

### 值守
- 夜间无人值守 [O-02]
- 交接记录为纸质
- 升级路径不清

### 告警响应
- 告警分散在 4 个平台

| 编号 | 能力域 | 要求 | 现状 | 符合性初判 | 优先级 |
|---|---|---|---|---|---|
| G-01 | 值守 | 7×24 值守 | 夜间无人值守 | 不符合 | 高 |
| G-02 | 告警响应 | 统一工单 | 告警分散 | 部分符合 | 中 |
"""


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    yield code, c, user[0]
    c.__exit__(None, None, None)


def _body(code: str, seq: int = 1, dcode: str = "D4") -> str:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return dsvc.get_version(dsvc.require_section(dsvc.require_deliverable(db, p, dcode), seq)).body


def test_split_pages_matches_export_rules():
    pages = ce._split_pages(1, "1　现状", PPT_BODY)
    assert [p["title"] for p in pages] == ["1　现状", "1　现状 · 值守", "1　现状 · 告警响应", "1　现状 · 告警响应"]
    assert pages[3]["table"] == 3 and pages[1]["heading"] is not None and len(pages[1]["lines"]) == 3
    els = ce._elements(pages[1], PPT_BODY.splitlines())
    kinds = [e["kind"] for e in els]
    assert kinds == ["title", "point", "point", "point", "footnote"] and els[1]["text"] == "夜间无人值守 [O-02]"
    assert ce._elements(pages[3], PPT_BODY.splitlines())[1]["kind"] == "chart"


def test_pages_status_and_page_actions(proj):
    code, c, name = proj
    _outline(c, code)
    _agent_write(code, name, 1, PPT_BODY)
    r = c.get(f"{_base(code)}/pages")
    assert r.status_code == 200, r.text
    pages = r.json()["pages"]
    assert pages[0]["status"] == "" and pages[1]["title"].endswith("值守")
    # 改要点 → 新版本，人工定稿
    r = c.post(f"{_base(code)}/pages/2", json={"action": "edit", "element": "point", "index": 1, "text": "交接改为电子记录"})
    assert r.status_code == 201, r.text
    assert "- 交接改为电子记录" in _body(code) and c.get(f"{_base(code)}/pages").json()["pages"][1]["status"] == "人工定稿"
    # 章标题页的标题不能在页上改；图表不能改字
    assert c.post(f"{_base(code)}/pages/1", json={"action": "edit", "element": "title", "text": "x"}).status_code == 409
    assert c.post(f"{_base(code)}/pages/4", json={"action": "edit", "element": "chart", "text": "x"}).status_code == 422
    # 拆页 → 多一页“（续）”
    assert c.post(f"{_base(code)}/pages/2", json={"action": "split"}).status_code == 201
    titles = [p["title"] for p in c.get(f"{_base(code)}/pages").json()["pages"]]
    assert "1　现状概述 · 值守（续）" in titles and len(titles) == 6
    # 与下一页合并 → 回到 4 页
    assert c.post(f"{_base(code)}/pages/2", json={"action": "merge"}).status_code == 201
    assert len(c.get(f"{_base(code)}/pages").json()["pages"]) == 5
    # 调顺序：值守 与 告警响应 互换
    assert c.post(f"{_base(code)}/pages/2", json={"action": "move", "dir": 1}).status_code == 201
    titles = [p["title"] for p in c.get(f"{_base(code)}/pages").json()["pages"]]
    assert titles[1].endswith("告警响应") and titles[2].endswith("值守")
    assert c.post(f"{_base(code)}/pages/1", json={"action": "move", "dir": 1}).status_code == 409
    # 删除一页
    assert c.post(f"{_base(code)}/pages/3", json={"action": "delete"}).status_code == 201
    assert "夜间无人值守 [O-02]" not in _body(code)
    assert c.post(f"{_base(code)}/pages/99", json={"action": "delete"}).status_code == 404
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.action == "deliverable.component_edit")).all()
        assert logs and all("交接" not in str(x.detail) for x in logs)


def _findings(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(Finding(project_id=p.id, fid="F-01", control_code="G-01", domain="值守", item="7×24 值守",
                       current="夜间无人值守", conclusion="unmet", priority="高", evidence_refs=["O-02"]))
        db.add(Finding(project_id=p.id, fid="F-02", control_code="G-02", domain="告警响应", item="统一工单",
                       current="告警分散", conclusion="partial", priority="中", evidence_refs=["O-03"]))
        db.add(Finding(project_id=p.id, fid="F-03", control_code="G-03", domain="度量", item="指标体系",
                       current="无", conclusion="unmet", priority="低", status="signed"))
        db.commit()


def test_rows_priority_needs_reason_and_syncs_word_ppt(proj):
    code, c, name = proj
    _outline(c, code)
    _agent_write(code, name, 1, PPT_BODY)
    _findings(code)
    base = f"/api/projects/{code}/components/findings"
    rows = {r["fid"]: r for r in c.get(base).json()["rows"]}
    assert rows["F-01"]["places"] == [{"deliverable": "D4", "seq": 1, "pages": [4]}] and rows["F-03"]["editable"] is False
    assert c.post(f"{base}/F-01", json={"action": "priority", "priority": "中"}).status_code == 422
    r = c.post(f"{base}/F-01", json={"action": "priority", "priority": "中", "reason": "客户已有夜班外包合同"})
    assert r.status_code == 201, r.text
    assert r.json()["synced"] == [{"deliverable": "D4", "seq": 1, "version": 2}]
    assert "| G-01 | 值守 | 7×24 值守 | 夜间无人值守 | 不符合 | 中 |" in _body(code)
    assert c.post(f"{base}/F-03", json={"action": "reject"}).status_code == 409
    r = c.post(f"{base}/F-02", json={"action": "edit", "fields": {"current": "告警分散在 4 个平台"}})
    assert r.status_code == 201 and "| 告警分散在 4 个平台 |" in _body(code)


def test_rows_merge_and_reject_remove_rows(proj):
    code, c, name = proj
    _outline(c, code)
    _agent_write(code, name, 1, PPT_BODY)
    _findings(code)
    base = f"/api/projects/{code}/components/findings"
    assert c.post(f"{base}/F-02", json={"action": "merge", "into": "F-02"}).status_code == 422
    r = c.post(f"{base}/F-02", json={"action": "merge", "into": "F-01"})
    assert r.status_code == 201, r.text
    body = _body(code)
    assert "G-02" not in body and "夜间无人值守；告警分散" in body
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        f1 = db.scalar(select(Finding).where(Finding.project_id == p.id, Finding.fid == "F-01"))
        assert f1.evidence_refs == ["O-02", "O-03"]
    assert c.post(f"{base}/F-01", json={"action": "reject"}).status_code == 201
    assert "G-01" not in _body(code) and [x["fid"] for x in c.get(base).json()["rows"]] == ["F-03"]
