"""五期 B30 段落级溯源（app/project/provenance.py）：每段记来源——知识条目编号 + 版本、项目事实、顾问手写、Agent 生成；
改稿与插入时按段继承；旧版本读时现场补算；审阅接口按段返回；导出不改正文。不建表、不加迁移（存 sources["blocks"]）。"""
import io
import secrets
import zipfile

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.main import app
from app.models import Deliverable, KbItem, Project, SectionVersion, User
from app.project import deliverables as dl
from app.project import provenance as pv
from app.seed import DELIVERABLES

from .conftest import create_user, logged_in_client


def _user(roles, projects=None):
    name, *_ = create_user(roles, projects)
    return name


@pytest.fixture(scope="module")
def people():
    return {"author": _user(("knowledge_expert",)), "expert": _user(("knowledge_expert",)),
            "admin": _user(("knowledge_admin",))}


def _approve(db, u, v):
    rv.submit(db, u["author"], v)
    rv.review(db, u["expert"], v, "content", "approve")
    rv.review(db, u["admin"], v, "compliance", "approve")


def _users(db, people):
    return {k: db.scalar(select(User).where(User.username == v)) for k, v in people.items()}


def _publish(people, title):
    with SessionLocal() as db:
        u = _users(db, people)
        m = ItemMeta(layer="L2", domain="OPS", product="SOC", doc_type="TPL", stage="设计", capabilities=["管理"])
        v = rv.new_item(db, u["author"], m, VersionContent(title=title, body=f"## {title}\n\n示范做法。",
                                                           source_type="public", source_detail="公开资料：示范"))
        _approve(db, u, v)
        return v.item.doc_id


def _bump(people, doc_id):
    """给条目发布第 2 版。"""
    with SessionLocal() as db:
        u = _users(db, people)
        item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
        v = rv.new_version(db, u["author"], item, VersionContent(title="第二版", body="## 第二版\n\n更新后的做法。",
                                                                  source_type="public", source_detail="公开资料：示范"))
        _approve(db, u, v)


def _project():
    code = f"PRV-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        p.deliverables = [Deliverable(code=f"D{i + 1}", title=t) for i, t in enumerate(DELIVERABLES)]
        db.add(p)
        db.commit()
    full = create_user(("consultant",), {code: "member"})
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == full[0]))
        dl.set_outline(db, u, p, next(x for x in p.deliverables if x.code == "D4"), ["第一章", "第二章"])
    _CREDS[full[0]] = full
    return code, full[0]


_CREDS: dict = {}


def _write(code, member, body, agent="", inserted=None):
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == member))
        d = next(x for x in p.deliverables if x.code == "D4")
        return dl.write_section(db, u, p, d, 1, body, agent_code=agent, inserted=inserted).version.sources["blocks"]


P1 = "日志集中采集覆盖核心系统，按示范做法分级保存 [{x}]。"
P2 = "访谈确认夜间值守由外包人员承担，交接记录不完整 [I-01]。"
P3 = "建议在三个月内补齐值守交接制度，并纳入月度运营例会检查。"


def test_split_and_kinds():
    assert pv.split_blocks("## 标题\n\n第一段\n第一段续\n\n\n第二段\n") == ["## 标题", "第一段\n第一段续", "第二段"]
    assert pv.labels({"origin": "agent", "kb": [{"doc_id": "L2-X", "version": 3}], "facts": ["I-01"]}) == \
        ["L2-X v3", "项目事实 I-01", "Agent 生成"]
    assert pv.labels({"origin": "manual", "edited": False, "kb": [], "facts": []}) == ["顾问手写"]
    assert pv.labels({"origin": "agent", "edited": True, "kb": [], "facts": []}) == ["Agent 生成（顾问改过）"]


def test_agent_write_then_consultant_edit_keeps_block_origin_and_kb_version(people):
    x = _publish(people, f"溯源测试-{secrets.token_hex(4)}")
    code, member = _project()
    blocks = _write(code, member, "\n\n".join([P1.format(x=x), P2, P3]), agent="report-writer")
    assert [b["origin"] for b in blocks] == ["agent"] * 3
    assert blocks[0]["kb"] == [{"ref": x, "doc_id": x, "version": 1, "found": True}]
    assert blocks[1]["facts"] == ["I-01"] and blocks[1]["kb"] == []
    assert all(len(b["sha"]) == 16 for b in blocks)

    _bump(people, x)                                    # 条目出了第 2 版
    new_para = f"新增段落：复核时引用同一条目的新版本 [{x}]。"
    p3_edited = P3.replace("三个月内", "两个月内")
    blocks = _write(code, member, "\n\n".join([P1.format(x=x), P2, p3_edited, new_para]))
    assert [(b["origin"], b.get("edited", False)) for b in blocks] == \
        [("agent", False), ("agent", False), ("agent", True), ("manual", False)]
    assert blocks[0]["kb"][0]["version"] == 1           # 原段落沿用写入时依据的版本
    assert blocks[3]["kb"][0]["version"] == 2           # 新段落记现行版本


def test_assist_inserted_paragraph_is_agent_via_api(people):
    code, member = _project()
    _write(code, member, P3)
    c = logged_in_client(app, _CREDS[member])
    snippet = "写稿助手插入：值守交接应双人签字并留存记录 [推断]。"
    r = c.put(f"/api/projects/{code}/deliverables/D4/sections/1",
              json={"body": f"{P3}\n\n{snippet}", "note": "含写稿助手插入内容", "base_version": 1,
                    "assist_inserted": [snippet]})
    assert r.status_code == 201, r.text
    blocks = r.json()["sources"]["blocks"]
    assert [(b["origin"], b.get("via", "")) for b in blocks] == [("manual", ""), ("agent", "assist")]
    assert blocks[1]["inferred"] is True
    assert r.json()["blocks"][1]["labels"] == ["模型推断", "Agent 生成"]
    assert r.json()["blocks"][1]["text"] == snippet

    r = c.put(f"/api/projects/{code}/deliverables/D4/sections/1",
              json={"body": "x" * 10, "assist_inserted": ["y" * (pv.MAX_INSERTED_CHARS + 1)]})
    assert r.status_code == 422


def test_legacy_version_blocks_computed_on_read(people):
    code, member = _project()
    _write(code, member, f"{P2}\n\n{P3}", agent="report-writer")
    with SessionLocal() as db:                          # 模拟 B30 之前写入的版本：sources 里没有 blocks
        p = db.scalar(select(Project).where(Project.code == code))
        d = next(x for x in p.deliverables if x.code == "D4")
        v = db.scalar(select(SectionVersion).where(SectionVersion.section_id == d.sections[0].id))
        v.sources = {k: val for k, val in v.sources.items() if k != "blocks"}
        db.commit()
    c = logged_in_client(app, _CREDS[member])
    r = c.get(f"/api/projects/{code}/deliverables/D4/sections/1")
    assert r.status_code == 200, r.text
    assert [b["origin"] for b in r.json()["blocks"]] == ["agent", "agent"]
    assert r.json()["blocks"][0]["facts"] == ["I-01"]


def test_export_body_unchanged_by_provenance(people):
    code, member = _project()
    _write(code, member, f"{P2}\n\n{P3}", agent="report-writer")
    c = logged_in_client(app, _CREDS[member])
    r = c.get(f"/api/projects/{code}/deliverables/D4/export", params={"format": "docx"})
    assert r.status_code == 200, r.text
    xml = zipfile.ZipFile(io.BytesIO(r.content)).read("word/document.xml").decode("utf-8")
    for label in ("Agent 生成", "顾问手写", "项目事实"):
        assert label not in xml                         # 来源只进附注 / 隐藏编号，不进正文
