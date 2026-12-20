"""六期 #1780（总成 v3.5 附录 F.4）：条目级 rev 乐观锁 409 差异 + 版本历史。

1. 409 detail 与前端冲突条（frontend/src/undo.js conflictOf）对齐：conflict、current_rev、base_rev、summary、by、at、fields；
2. 速记只有作者在收尾前能改，“完成收尾”只给主问；
3. 版本历史：版本号、谁、何时、来源、差异；“恢复到此版”= 新建一版，不改历史；
4. 审计不记原文。虚拟客户数据，项目现建。
"""
import json

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, EditVersion, Project
from app.project import research

from .conftest import create_user, logged_in_client
from .test_deliverables import _base as _dbase
from .test_deliverables import _new_project
from .test_onsite_research_1585 import _base, _note, _run_jobs, _session, _wrap, proj  # noqa: F401

CONFLICT_KEYS = {"conflict", "current_rev", "base_rev", "summary", "by", "at", "fields"}


def test_note_author_only_conflict_diff_history_restore(proj):  # noqa: F811
    code, lead, scribe, _, lu, su = proj
    s = _session(lead, code, lead=lu, scribe=su)
    n = _note(lead, code, s["id"], "fact", text="每季度开一次安全例会", checkpoint="CP-ORG-01")
    url = f"{_base(code)}/sessions/{s['id']}/items/{n['id']}"
    r = scribe.post(f"{url}/checkpoint", json={"checkpoint": "CP-X", "rev": 0})
    assert r.status_code == 403                                     # 别人只能追加，不能改作者的速记
    _note(scribe, code, s["id"], "fact", text="记录人追加一条")       # 追加不冲突
    assert lead.post(f"{url}/checkpoint", json={"checkpoint": "CP-ORG-02", "rev": 0}).status_code == 200
    r = lead.post(f"{url}/checkpoint", json={"checkpoint": "CP-ORG-03", "rev": 0})
    assert r.status_code == 409
    d = r.json()["detail"]
    assert CONFLICT_KEYS <= set(d) and d["current_rev"] == 1 and d["base_rev"] == 0
    assert d["by"] == lu and d["at"] and d["fields"] == ["挂点"]

    h = lead.get(f"{url}/history").json()["versions"]
    assert [v["version"] for v in h] == [1, 0]
    assert h[1]["source"] == "meeting" and h[1]["source_name"] == "会议" and h[1]["by"] == lu
    assert h[0]["source_name"] == "人" and h[0]["changes"] == [
        {"field": "checkpoint", "label": "挂点", "before": "CP-ORG-01", "after": "CP-ORG-02"}]

    assert scribe.post(f"{url}/restore", json={"version": 0, "rev": 1}).status_code == 403
    assert lead.post(f"{url}/restore", json={"version": 0, "rev": 0}).status_code == 409
    assert lead.post(f"{url}/restore", json={"version": 1, "rev": 1}).status_code == 409    # 与当前相同
    r = lead.post(f"{url}/restore", json={"version": 0, "rev": 1})
    assert r.status_code == 200 and r.json()["checkpoint"] == "CP-ORG-01" and r.json()["rev"] == 2
    h = lead.get(f"{url}/history").json()["versions"]
    assert [v["version"] for v in h] == [2, 1, 0] and h[0]["note"] == "恢复到第 0 版"   # 新建一版，历史不动
    assert h[1]["data"]["checkpoint"] == "CP-ORG-02"

    assert scribe.post(f"{_base(code)}/sessions/{s['id']}/wrap", json={}).status_code == 403   # 完成收尾只给主问
    _wrap(lead, code, s["id"])
    assert lead.post(f"{url}/restore", json={"version": 1, "rev": 2}).status_code == 409        # 收尾后锁定
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.project_code == code)).all()
        assert "安全例会" not in json.dumps([x.detail for x in logs], ensure_ascii=False)       # 审计不记原文


def test_point_history_restore_and_conflict(proj):  # noqa: F811
    code, lead, scribe, pm, lu, su = proj
    s = _session(lead, code, lead=lu, scribe=su)
    _note(lead, code, s["id"], "gap", text="没有演练记录", checkpoint="CP-2")
    _wrap(lead, code, s["id"])
    _run_jobs()
    pt = next(p for g in lead.get(f"{_base(code)}/points?session={s['id']}").json()["groups"] for p in g["points"])
    url = f"{_base(code)}/points/{pt['id']}"
    assert scribe.post(url, json={"action": "edit", "statement": "未见演练记录", "rev": 0}).status_code == 200
    r = lead.post(url, json={"action": "edit", "statement": "演练不足", "rev": 0})
    assert r.status_code == 409
    d = r.json()["detail"]
    assert CONFLICT_KEYS <= set(d) and d["by"] == su and set(d["fields"]) == {"陈述", "状态"}

    h = lead.get(f"{url}/history").json()["versions"]
    assert [v["version"] for v in h] == [1, 0] and h[1]["source"] == "meeting"
    assert {c["label"] for c in h[0]["changes"]} == {"陈述", "状态"} and h[0]["by"] == su
    r = pm.post(f"{url}/restore", json={"version": 0, "rev": 1})
    assert r.status_code == 200 and r.json()["statement"] == "没有演练记录" and r.json()["status"] == "draft"
    assert r.json()["rev"] == 2
    assert [v["version"] for v in lead.get(f"{url}/history").json()["versions"]] == [2, 1, 0]
    other = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    assert other.post(f"{url}/restore", json={"version": 1, "rev": 2}).status_code == 403
    assert other.get(f"{url}/history").status_code == 200                 # 项目成员都能看历史
    other.__exit__(None, None, None)
    assert lead.post(f"{url}/restore", json={"version": 9, "rev": 2}).status_code == 404

    with SessionLocal() as db:                                            # 删除项目时一并删除
        pid = db.scalar(select(Project.id).where(Project.code == code))
        assert research.delete_for_project(db, pid) > 0
        assert not db.scalars(select(EditVersion).where(EditVersion.project_id == pid)).all()
        db.rollback()


def test_section_conflict_diff_history_restore():
    code = _new_project()
    u = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, u)
    c.put(f"{_dbase(code)}/outline", json={"titles": ["现状", "差距分析"]})
    assert c.put(f"{_dbase(code)}/sections/1", json={"body": "SOC 现有 6 人。[推断]", "note": "初稿"}).status_code == 201
    assert c.put(f"{_dbase(code)}/sections/1", json={"body": "SOC 现有 6 人，夜间无人。[推断]",
                                                     "base_version": 1}).status_code == 201
    r = c.put(f"{_dbase(code)}/sections/1", json={"body": "另一个人的改法", "base_version": 1})
    assert r.status_code == 409
    d = r.json()["detail"]
    assert CONFLICT_KEYS <= set(d) and d["by"] == u[0] and d["fields"] == ["正文"] and d["current_rev"] == 2

    h = c.get(f"{_dbase(code)}/sections/1/history").json()
    assert [v["version"] for v in h["versions"]] == [2, 1] and h["versions"][0]["source_name"] == "人"
    assert any("夜间无人" in x for x in h["versions"][0]["diff"]) and h["versions"][1]["diff"] == []
    assert c.post(f"{_dbase(code)}/sections/1/restore", json={"version": 1, "base_version": 1}).status_code == 409
    r = c.post(f"{_dbase(code)}/sections/1/restore", json={"version": 1, "base_version": 2})
    assert r.status_code == 201 and r.json()["current_version"] == 3 and "夜间" not in r.json()["body"]
    assert r.json()["note"] == "恢复到 v1"
    assert [m["version"] for m in r.json()["versions"]] == [3, 2, 1]                 # 不改历史
    assert c.post(f"{_dbase(code)}/sections/1/restore", json={"version": 9}).status_code == 404
    c.__exit__(None, None, None)


def test_facts_conflict_has_who_when_fields():
    code = _new_project()
    u = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, u)
    url = f"/api/projects/{code}/facts/risks.assumptions"
    assert c.put(url, json={"value": "客户按期提供资料"}, headers={"If-Match": "0"}).status_code == 200
    r = c.put(url, json={"value": "基于旧值的修改"}, headers={"If-Match": "0"})
    assert r.status_code == 409
    d = r.json()["detail"]
    assert CONFLICT_KEYS <= set(d) and d["by"] == u[0] and d["at"] and d["current_rev"] == 1
    assert d["revision"] == 1 and d["message"]                                          # 旧字段保留
    c.__exit__(None, None, None)
