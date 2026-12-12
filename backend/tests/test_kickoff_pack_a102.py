"""六期 A102：启动包会前版四件与“请您确认”A～G 预填（docs/项目交付整体框架.md v0.3 第 ③ 步、示意 36）。

虚拟客户数据；项目用 test_deliverables._new_project 现建（SOC 产品，配置 inputs 有 personas 与 materials）。
"""
import io
import zipfile

import pytest
from docx import Document
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import Deliverable, Project
from app.project import kickoff_pack as kp
from app.project import meetings as mt

from .conftest import create_user, logged_in_client
from .test_contract_a40 import _card, _store
from .test_deliverables import _new_project

SCOPE = "总行信息科技部及两家分行（虚拟）"


@pytest.fixture()
def proj():
    code = _new_project()
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    return code, member


def _pack(c, code: str) -> dict:
    r = c.get(f"/api/projects/{code}/kickoff-pack")
    assert r.status_code == 200, r.text
    return r.json()


def _item(pack: dict, key: str) -> dict:
    return next(i for i in pack["confirm"] if i["key"] == key)


def _docx_text(data: bytes) -> str:
    d = Document(io.BytesIO(data))
    cells = [c.text for t in d.tables for r in t.rows for c in r.cells]
    return "\n".join([p.text for p in d.paragraphs] + cells)


def test_pack_lists_four_items_and_prefills_a_to_g_with_sources(proj):
    code, member = proj
    _store(code, _card(in_scope=SCOPE))
    pack = _pack(member, code)
    assert [i["key"] for i in pack["items"]] == ["ppt", "confirm_sheet", "materials", "notice"]
    notice = next(i for i in pack["items"] if i["key"] == "notice")
    assert "待法务" in notice["note"]
    # A～G 与 A103 同一份清单（字段名以 meetings.CATALOG 为准）
    assert [i["key"] for i in pack["confirm"]] == [s.key for s in mt.CATALOG["kickoff"]]
    assert _item(pack, "scope_org")["suggested"] == SCOPE and _item(pack, "scope_org")["source"] == "合同要点卡"
    roles = _item(pack, "interviewees")
    assert roles["source"] == kp.BASELINE and "安全负责人" in roles["suggested"]
    mats = _item(pack, "materials")
    assert mats["source"] == kp.BASELINE and "组织架构与安全岗位职责文件" in mats["suggested"]
    assert _item(pack, "transfer")["source"] == kp.TIER_RULE
    # 右栏只放存疑、与黄金样例差异、质量门
    assert set(pack["rail"]) == {"doubts", "golden", "gates"}
    assert "escalation" in {d["key"] for d in pack["rail"]["doubts"]}
    assert "scope_org" not in {d["key"] for d in pack["rail"]["doubts"]}
    assert {g["key"] for g in pack["rail"]["gates"]} >= {"card", "tier", "guard", "qualification"}
    assert pack["export"]["ready"] is False


def test_strict_tier_says_materials_stay_onsite():
    code = _new_project("strict")
    member = logged_in_client(app, create_user(("consultant",), {code: "member"}))
    pack = _pack(member, code)
    assert "不出客户现场" in _item(pack, "transfer")["suggested"]
    assert _item(pack, "take_away")["suggested"].startswith("不能")


def test_confirm_sheet_and_notice_docx(proj):
    code, member = proj
    _store(code, _card(in_scope=SCOPE))
    r = member.get(f"/api/projects/{code}/kickoff-pack/confirm_sheet")
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
    text = _docx_text(r.content)
    assert "请您确认" in text and SCOPE in text and "问题升级路径" in text
    assert "测评结论" not in text and "认证结论" not in text
    r = member.get(f"/api/projects/{code}/kickoff-pack/notice")
    assert r.status_code == 200 and "待法务" in _docx_text(r.content)
    assert member.get(f"/api/projects/{code}/kickoff-pack/nope").status_code == 404


def test_export_all_only_after_internal_review_signed(proj):
    code, member = proj
    assert member.get(f"/api/projects/{code}/kickoff-pack/export").status_code == 409
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d1 = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == "D1"))
        d1.status = "signed"
        db.commit()
    assert _pack(member, code)["export"]["ready"] is True
    r = member.get(f"/api/projects/{code}/kickoff-pack/export")
    assert r.status_code == 200, r.text
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert any("范围与计划确认单" in n for n in names) and any("授权与告知书" in n for n in names)


def test_non_member_404(proj):
    code, _ = proj
    other = logged_in_client(app, create_user(("consultant",), {}))
    assert other.get(f"/api/projects/{code}/kickoff-pack").status_code == 404


def test_issue_1335_where_to_confirm_defaults(proj):
    """issue 1335（54-v4 m1）：请您确认清单带“在哪确认”——需客户内部请示 / 协调的默认会后，其余会上。"""
    code, member = proj
    pack = _pack(member, code)
    assert _item(pack, "exec_audience")["where"] == "after" and _item(pack, "exec_audience")["why"] == "需客户内部请示"
    assert _item(pack, "interviewees")["where"] == "after" and _item(pack, "interviewees")["why"] == "需客户内部协调"
    assert _item(pack, "scope_org")["where"] == "on" and _item(pack, "scope_org")["why"] == ""
    assert {i["where"] for i in pack["confirm"]} == {"on", "after"}
