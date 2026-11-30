"""五期 A21：签署锁定知识版本、更正版 / 增量版、基线交付包版本与依据清单。

- 签署时的依据清单按 B30 段落来源锁定（条目编号 + 写入时版本 + 章节段落），知识库出新版后清单不变；
- 依据出新版 → 增量版，依据废止或被替代 → 更正版：项目经理一键生成草稿，只改受影响段落（加“待更正”标记），
  其他段落逐字不变；标记删掉前签署门禁不放行；专家只看增量段落；
- 基线交付包项目（BASELINE_PROJECTS）：依据变化时平台自动出增量版；包版本 = 签署版本号；客户项目不自动重开。
"""
from __future__ import annotations

import secrets

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import basis_change
from app.main import app
from app.models import AuditLog, Deliverable, KbItem, Project, SignOff, User
from app.project import basis_lock, quality
from app.project import deliverables as dl
from app.seed import DELIVERABLES

from .conftest import create_user, logged_in_client
from .test_deliverables import _publish_kb as _publish_shared

REF = "GB/T 99990"   # 独有标准号：不与检索测试的 GB/T 22239 8.1.5 精确匹配抢名额（CI 的 PostgreSQL 共用库）


def _publish_kb(title: str) -> str:
    return _publish_shared(title, ref_document=REF, clause="7.7.7")


KEEP = "访谈确认夜间值守由外包人员承担，交接记录不完整。"


def _project(prefix: str = "A21") -> tuple[str, tuple, tuple]:
    code = f"{prefix}-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        p.deliverables = [Deliverable(code=f"D{i + 1}", title=t) for i, t in enumerate(DELIVERABLES)]
        db.add(p)
        db.commit()
    manager = create_user(("consultant",), {code: "manager"})
    member = create_user(("consultant",), {code: "member"})
    return code, manager, member


def _d(db, code: str) -> tuple[Project, Deliverable]:
    p = db.scalar(select(Project).where(Project.code == code))
    return p, next(x for x in p.deliverables if x.code == "D4")


def _write_and_sign(code: str, member: str, doc_id: str) -> None:
    """成员写两章（第 1 章第 1 段引用条目），再按签署记录钉住版本、置为已签署（签署门禁另有测试）。"""
    with SessionLocal() as db:
        p, d = _d(db, code)
        u = db.scalar(select(User).where(User.username == member))
        dl.set_outline(db, u, p, d, ["现状梳理", "整改建议"])
        dl.write_section(db, u, p, d, 1, f"日志集中采集按依据分级保存【依据：GB/T 99990 2019 7.7.7｜{doc_id}】。\n\n{KEEP}",
                         agent_code="report-writer")
        dl.write_section(db, u, p, d, 2, "建议三个月内补齐值守交接制度。")
        db.add(SignOff(project_id=p.id, deliverable_id=d.id, action="sign", revision=d.revision,
                       versions={str(s.seq): s.current_version for s in d.sections}, actor="pm"))
        d.status = "signed"
        db.commit()


def _new_kb_version(doc_id: str, status: str = "current") -> None:
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
        basis_change.publish_status(db, "platform:basis-check", item, status=status,
                                    replaced_by="GB/T 1-2026" if status == "superseded" else "",
                                    effective=None, note="官网核对")


def _basis(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}/deliverables/D4/basis")
    assert r.status_code == 200, r.text
    return r.json()


def test_sign_locks_basis_versions_then_increment_only_touches_affected_paragraph():
    doc_id = _publish_kb(f"A21 锁定测试依据 {secrets.token_hex(3)}")
    code, manager, member = _project()
    _write_and_sign(code, member[0], doc_id)
    m = logged_in_client(app, manager)
    b = _basis(m, code)
    assert b["signed_version"] == 1 and b["changes"] == [] and b["pending"] is None
    assert [(e["doc_id"], e["version"], e["sections"]) for e in b["basis"]] == \
        [(doc_id, 1, [{"section": 1, "blocks": [0]}])]

    _new_kb_version(doc_id)                              # 依据出了第 2 版：锁定的清单不变，只报变化
    b = _basis(m, code)
    assert b["basis"][0]["version"] == 1
    assert [(x["change"], x["current_version"]) for x in b["changes"]] == [("updated", 2)]

    w = logged_in_client(app, member)
    assert w.post(f"/api/projects/{code}/deliverables/D4/correction").status_code == 403   # 只有项目经理
    r = m.post(f"/api/projects/{code}/deliverables/D4/correction")
    assert r.status_code == 201, r.text
    out = r.json()
    assert (out["kind"], out["name"], out["version"], out["sections"], out["blocks"]) == \
        ("increment", "增量版", 2, [1], 1)
    st = out["state"]
    assert st["status"] == "drafting" and st["pending"]["name"] == "增量版"
    inc = st["increment"]                                # 专家只审增量：只有第 1 章的第 1 段
    assert [(x["section"], x["from_version"], x["to_version"], x["removed"]) for x in inc] == [(1, 1, 2, 1)]
    assert len(inc[0]["changed"]) == 1 and basis_lock.MARK in inc[0]["changed"][0]["text"]
    assert f"{doc_id} v1 已发布新版本" in inc[0]["changed"][0]["text"]
    with SessionLocal() as db:
        _, d = _d(db, code)
        body = dl.get_version(d.sections[0]).body
        assert body.split("\n\n")[1] == KEEP                # 其余段落逐字不变
        assert d.sections[0].stale_reason and d.sections[1].current_version == 1
        g = quality.gate(db, d)
        assert any("待更正" in x for x in g.reasons)
        flow = db.scalars(select(SignOff).where(SignOff.deliverable_id == d.id).order_by(SignOff.id)).all()
        assert [s.action for s in flow] == ["sign", "correct"] and flow[-1].comment.startswith("增量版 v2")
        a = db.scalars(select(AuditLog).where(AuditLog.action == "deliverable.correction")
                       .order_by(AuditLog.id.desc())).first()
        assert a is not None and doc_id in a.detail and "日志集中采集" not in a.detail   # 审计不记正文
    assert m.post(f"/api/projects/{code}/deliverables/D4/correction").status_code == 409    # 已在更正中

    with SessionLocal() as db:                           # 顾问改写受影响段落、删去标记后门禁不再因标记拦
        p, d = _d(db, code)
        u = db.scalar(select(User).where(User.username == member[0]))
        dl.write_section(db, u, p, d, 1, f"日志集中采集按现行依据分级保存【依据：GB/T 99990 2019 7.7.7｜{doc_id}】。\n\n{KEEP}")
        assert not any("待更正" in x for x in quality.gate(db, d).reasons)
        assert basis_lock.marked_sections(d) == []


def test_repealed_basis_gives_correction_and_unchanged_basis_refuses():
    doc_id = _publish_kb(f"A21 废止测试依据 {secrets.token_hex(3)}")
    code, manager, member = _project()
    _write_and_sign(code, member[0], doc_id)
    m = logged_in_client(app, manager)
    assert m.post(f"/api/projects/{code}/deliverables/D4/correction").status_code == 409    # 依据没变化
    _new_kb_version(doc_id, "superseded")
    b = _basis(m, code)
    assert [x["change"] for x in b["changes"]] == ["repealed"]
    r = m.post(f"/api/projects/{code}/deliverables/D4/correction")
    assert r.status_code == 201 and r.json()["kind"] == "correction" and r.json()["name"] == "更正版"
    with SessionLocal() as db:                           # 客户项目不自动重开：没有 trigger=basis-change 的记录
        a = db.scalars(select(AuditLog).where(AuditLog.action == "deliverable.correction",
                                              AuditLog.project_code == code)).all()
        assert len(a) == 1 and "basis-change" not in str(a[0].detail)


def test_non_member_404_and_baseline_package_auto_increment(monkeypatch):
    doc_id = _publish_kb(f"A21 基线包测试依据 {secrets.token_hex(3)}")
    code, manager, member = _project("SOC-BASE")
    other, _, _ = _project()
    monkeypatch.setattr(get_settings(), "baseline_projects", f"{code},IRE-BASE")
    _write_and_sign(code, member[0], doc_id)
    _write_and_sign(other, create_user(("consultant",), {other: "member"})[0], doc_id)
    m = logged_in_client(app, manager)
    pkg = m.get(f"/api/projects/{code}/baseline").json()
    assert pkg["baseline"] is True and pkg["version"] == 1
    assert pkg["basis"] == [{"doc_id": doc_id, "version": 1, "deliverables": ["D4"]}]
    outsider = logged_in_client(app, create_user(("consultant",), {}))
    assert outsider.get(f"/api/projects/{code}/baseline").status_code == 404
    assert outsider.get(f"/api/projects/{code}/deliverables/D4/basis").status_code == 404

    _new_kb_version(doc_id)                              # 依据出新版：基线包自动出增量版，客户项目不动
    with SessionLocal() as db:
        _, d = _d(db, code)
        _, od = _d(db, other)
        assert d.status == "drafting" and od.status == "signed"
        a = db.scalars(select(AuditLog).where(AuditLog.action == "deliverable.correction",
                                              AuditLog.project_code == code)).all()
        assert len(a) == 1 and "basis-change" in str(a[0].detail) and a[0].actor == manager[0]
    pkg = m.get(f"/api/projects/{code}/baseline").json()
    assert [(x["code"], x["pending"]) for x in pkg["deliverables"] if x["code"] == "D4"] == [("D4", "增量版")]


@pytest.mark.parametrize("raw", ["", " "])
def test_no_baseline_configured_is_noop(monkeypatch, raw):
    monkeypatch.setattr(get_settings(), "baseline_projects", raw)
    with SessionLocal() as db:
        assert basis_lock.on_kb_published(db) == []
