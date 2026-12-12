"""六期 #1277（54-v4 EXPCHK）：导出框的导出前自动检查与对外格式（只读接口）。"""
from __future__ import annotations

import hashlib

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import Deliverable, DeliverableSection, Finding, Project, SectionVersion

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project


def _client(code: str):
    return logged_in_client(app, create_user(("consultant",), {code: "member"}))


def _items(r) -> dict[str, dict]:
    assert r.status_code == 200, r.text
    return {i["key"]: i for i in r.json()["items"]}


def _raw_write(code: str, body: str, dcode: str = "D4") -> None:
    """绕过写入检查直接落一个版本（模拟历史数据或规则收紧前的正文）。"""
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == dcode))
        s = DeliverableSection(deliverable_id=d.id, seq=1, title="现状", current_version=1, created_by="t")
        db.add(s)
        db.flush()
        db.add(SectionVersion(section_id=s.id, version=1, body=body, char_count=len(body),
                              body_sha=hashlib.sha256(body.encode()).hexdigest(), sources={}, author="t"))
        db.commit()


def test_clean_standard_passes_and_version_tracks_exports():
    code = _new_project()
    c = _client(code)
    try:
        c.put(f"{_base(code)}/outline", json={"titles": ["现状", "建议"]})
        c.put(f"{_base(code)}/sections/1", json={"body": "差距分析：日志留存不足。"})
        c.put(f"{_base(code)}/sections/2", json={"body": "整改建议：补齐日志平台。"})
        r = c.get(f"{_base(code)}/export/precheck")
        it = _items(r)
        assert r.json()["blocked"] is False
        assert it["qualification"]["level"] == "ok" and it["placeholder"]["level"] == "na"
        assert it["deid"]["level"] == "ok" and it["facts"]["level"] == "ok"
        assert it["version"]["level"] == "warn" and "首次导出" in it["version"]["detail"]   # 未签署：草稿水印
        assert {f["key"] for f in r.json()["format"]} == {"cover", "glossary", "revision"}

        assert c.get(f"{_base(code)}/export").status_code == 200
        c.put(f"{_base(code)}/sections/2", json={"body": "整改建议：补齐日志平台并定期复核。"})
        r = c.get(f"{_base(code)}/export/precheck")
        assert "本次 1 章修订" in _items(r)["version"]["detail"]
        rev = next(f for f in r.json()["format"] if f["key"] == "revision")
        assert "第 2 章" in rev["detail"] and "第 1 章" not in rev["detail"]
        # 内部版导出不算“客户上次收到”
        assert c.get(f"{_base(code)}/export?edition=internal").status_code == 200
        assert "本次 1 章修订" in _items(c.get(f"{_base(code)}/export/precheck"))["version"]["detail"]
        assert c.get(f"{_base(code)}/export/precheck?edition=x").status_code == 422
    finally:
        c.__exit__(None, None, None)


def test_qualification_blocks():
    code = _new_project()
    _raw_write(code, "经评估，该系统通过测评，等保达标。")
    c = _client(code)
    try:
        r = c.get(f"{_base(code)}/export/precheck")
        assert r.json()["blocked"] is True and _items(r)["qualification"]["level"] == "block"
        assert "通过测评" not in r.text                     # 不回显正文
    finally:
        c.__exit__(None, None, None)


def test_strict_placeholder_blocks_and_clean_passes():
    code = _new_project("strict")
    _raw_write(code, "张三负责的核心业务系统 10.1.2.0/24 网段未做隔离。")
    c = _client(code)
    try:
        r = c.get(f"{_base(code)}/export/precheck")
        assert _items(r)["placeholder"]["level"] == "block" and r.json()["blocked"] is True
        assert "张三" not in r.text and "10.1.2" not in r.text
    finally:
        c.__exit__(None, None, None)
    code = _new_project("strict")
    _raw_write(code, "【系统A】的【部门X】未建立日志留存制度。")
    c = _client(code)
    try:
        assert _items(c.get(f"{_base(code)}/export/precheck"))["placeholder"]["level"] == "ok"
    finally:
        c.__exit__(None, None, None)


def test_deid_and_facts_warn_on_client_edition_only():
    code = _new_project()
    _raw_write(code, "F-01 日志留存不足 [推断]。F-02 已整改。【内部：待老王核对】")
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add_all([Finding(project_id=p.id, fid="F-01", status="draft", evidence_refs=[]),
                    Finding(project_id=p.id, fid="F-02", status="confirmed", evidence_refs=["I-01"])])
        db.commit()
    c = _client(code)
    try:
        r = c.get(f"{_base(code)}/export/precheck")
        it = _items(r)
        assert r.json()["blocked"] is False and r.json()["warnings"] >= 2
        assert it["deid"]["level"] == "warn" and "第 1 章" in it["deid"]["detail"]
        assert it["facts"]["level"] == "warn" and "F-01" in it["facts"]["detail"] and "F-02" not in it["facts"]["detail"]
        assert "待客户补充证据" in it["facts"]["detail"]
        assert _items(c.get(f"{_base(code)}/export/precheck?edition=internal"))["deid"]["level"] == "na"
    finally:
        c.__exit__(None, None, None)


def test_non_member_404():
    code = _new_project()
    other = _client(_new_project())
    try:
        assert other.get(f"{_base(code)}/export/precheck").status_code == 404
    finally:
        other.__exit__(None, None, None)
