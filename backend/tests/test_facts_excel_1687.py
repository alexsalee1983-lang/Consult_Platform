"""六期 issue 1687 第 5 项：导出项目全景（演示 v10 3333）——xlsx 带隐藏编号，离线核对后经统一导入回来。

- 导出：全部维度字段一行一项，隐藏编号 = 字段键@修订号，“回答”列预填当前值；合同要点基线（只读维度、关口锁定）标只读；
  审计 facts.export 只记条数与哈希。
- 导回（统一导入 identify）：按隐藏编号对位，只列改过的格；只读列改了标 readonly 不写回；导出后平台里又改过的项标 conflict；
  别的项目的全景拒收。apply 只写接受的、已对位的项，经 facts.save（来源 = 回收件，留修订）。
- 非成员 404。"""
import json

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Project
from app.project import client_excel as ce
from app.project import facts_excel

from .conftest import create_user, logged_in_client
from .test_deliverables import _new_project


def _client(code: str):
    return logged_in_client(app, create_user(("consultant",), {code: "member"}))


def _items(code: str) -> list[ce.Item]:
    with SessionLocal() as db:
        return facts_excel.items(db, db.scalar(select(Project).where(Project.code == code)))


def _edited(code: str, items: list[ce.Item], changes: dict[str, str], project: str = "") -> bytes:
    """模拟客户在“回答”列改值：按导出时的条目重建文件（版式同导出）。"""
    for it in items:
        k = it.code.rsplit("@", 1)[0]
        if k in changes:
            it.value = changes[k]
    return ce.build(facts_excel.KIND, facts_excel.PACK, project or code, items)


def _imp(c, code: str, data: bytes):
    return c.post(f"/api/projects/{code}/import", files={"file": ("全景.xlsx", data, "application/octet-stream")})


def test_export_has_hidden_ids_prefilled_values_and_readonly():
    code = _new_project()
    c = _client(code)
    assert c.put(f"/api/projects/{code}/facts/risks.assumptions", json={"value": "客户按期提供资料"},
                 headers={"If-Match": "0"}).status_code == 200
    r = c.get(f"/api/projects/{code}/facts/export.xlsx")
    assert r.status_code == 200, r.text
    assert "spreadsheetml" in r.headers["content-type"]
    from app.project.selfeval import read_sheets
    sheets = dict(read_sheets(r.content))
    assert sheets[ce.META][0][1] == facts_excel.KIND and sheets[ce.META][0][7] == code
    rows = [x for name, rs in sheets.items() if name not in (ce.COVER, ce.PROGRESS, ce.META) for x in rs]
    hit = next(x for x in rows if x and x[0] == "risks.assumptions@1")
    assert hit[ce.ANS_COL] == "客户按期提供资料"
    scope = next(x for x in rows if x and x[0].startswith("scope.scope@"))
    assert "只读" in scope[ce.HINT_COL]
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "facts.export", AuditLog.project_code == code)).all()
    assert a and "客户按期提供资料" not in json.dumps(a[-1].detail, ensure_ascii=False)


def test_import_back_lists_changes_readonly_conflict_and_applies_accepted():
    code = _new_project()
    c = _client(code)
    assert c.put(f"/api/projects/{code}/facts/risks.risks", json={"value": "资料延迟"},
                 headers={"If-Match": "0"}).status_code == 200
    items = _items(code)
    data = _edited(code, items, {"risks.assumptions": "客户两周内提供资料", "scope.scope": "改范围",
                                 "risks.risks": "资料延迟与人员变动"})
    # 导出后平台里又改了 risks.risks → 冲突
    assert c.put(f"/api/projects/{code}/facts/risks.risks", json={"value": "资料延迟（平台里改）"},
                 headers={"If-Match": "1"}).status_code == 200
    r = _imp(c, code, data)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["type"] == "panorama" and out["status"] == "matched"
    by = {i["id"]: i for i in out["items"]}
    assert by["risks.assumptions"]["status"] == "matched" and by["risks.assumptions"]["new"] == "客户两周内提供资料"
    assert by["scope.scope"]["status"] == "readonly"
    assert by["risks.risks"]["status"] == "conflict"
    assert len(by) == 3                                       # 没改的格不列
    r = c.post(f"/api/projects/{code}/import/{out['batch']}/apply",
               files={"file": ("全景.xlsx", data, "application/octet-stream")},
               data={"accept": json.dumps(["risks.assumptions", "scope.scope", "risks.risks"]), "reject": "[]"})
    assert r.status_code == 200, r.text
    assert r.json()["changed"] == ["risks.assumptions"]
    f = {x["key"]: x for d in c.get(f"/api/projects/{code}/facts").json()["dimensions"] for x in d["fields"]}
    assert f["risks.assumptions"]["value"] == "客户两周内提供资料" and f["risks.assumptions"]["source_type"] == "return"
    assert f["risks.risks"]["value"] == "资料延迟（平台里改）"
    assert f["scope.scope"]["value"] != "改范围"


def test_foreign_panorama_refused_and_non_member_404():
    code, other = _new_project(), _new_project()
    c = _client(code)
    data = _edited(code, _items(code), {"risks.assumptions": "x"}, project=other)
    r = _imp(c, code, data)
    assert r.status_code == 422 and "不是本项目" in r.text
    outsider = logged_in_client(app, create_user(("consultant",)))
    assert outsider.get(f"/api/projects/{code}/facts/export.xlsx").status_code == 404
