"""六期 A218（#1511）：SOC / IRE 产品模板包 v1 导入公司模板库——列表、版本记录、三类预览、新立项默认关联 v1。"""
import secrets
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import User
from app.products import packs
from app.project import configs

from .conftest import create_user, logged_in_client

REPO = Path(__file__).resolve().parents[2]


def _c(roles, projects=None):
    return logged_in_client(app, create_user(roles, projects))


@pytest.fixture(scope="module")
def km():
    c = _c(("knowledge_admin",))
    yield c
    c.close()


def test_list_soc_ire_v1_active_pending_expert(km):
    r = km.get("/api/settings/template-packs")
    assert r.status_code == 200, r.text
    by = {p["product"]: p for p in r.json()["packs"]}
    for code in ("SOC", "IRE"):
        cur = by[code]["current"]
        assert cur["version"] == "v1" and cur["status"] == "active" and cur["status_name"] == "已生效"
        assert cur["expert_pending"] is True and cur["expert_review"] == "pending"


def test_version_record_has_first_edition_and_source(km):
    for code in ("SOC", "IRE"):
        vs = km.get(f"/api/settings/template-packs/{code}").json()["versions"]
        assert vs[0]["label"] == "v1 首版" and vs[0]["date"] == "2026-12-15"
        assert vs[0]["source"] == "统筹首稿 · 通用模型补"


@pytest.mark.parametrize("code", ["SOC", "IRE"])
def test_three_previews_report_questionnaire_interview(km, code):
    files = km.get(f"/api/settings/template-packs/{code}").json()["files"]
    kinds = {f["kind"]: f["key"] for f in files}
    assert {"report", "questionnaire", "interview"} <= set(kinds)
    for kind in ("report", "questionnaire", "interview"):
        r = km.get(f"/api/settings/template-packs/{code}/files/{kinds[kind]}")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["version"] == "v1" and body["text"].startswith("# ") and code in body["text"][:80]


def test_unknown_pack_or_file_404_and_no_path_join(km):
    assert km.get("/api/settings/template-packs/XXX").status_code == 404
    assert km.get("/api/settings/template-packs/SOC/files/99").status_code == 404
    assert km.get("/api/settings/template-packs/SOC/files/..%2Fpack.yaml").status_code == 404


def test_business_roles_can_read_others_403():
    assert _c(("consultant",)).get("/api/settings/template-packs").status_code == 200
    assert _c(("sys_admin",)).get("/api/settings/template-packs").status_code == 403


@pytest.mark.parametrize("product", ["SOC", "IRE"])
def test_new_project_defaults_to_pack_v1(product):
    pm = create_user(roles=("consultant",))
    code = f"PK{product}-{secrets.token_hex(2).upper()}"
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == pm[0]))
        p = configs.create(db, actor=pm[0], code=code, tier="standard", manager=user, product=product)
        assert configs.snapshot(db, p)["template_pack"] == {"product": product, "version": "v1"}
    c = logged_in_client(app, pm)
    assert c.get(f"/api/projects/{code}").json()["template_pack"] == {"product": product, "version": "v1"}
    opts = {o["code"]: o for o in c.get("/api/catalog/products").json()}
    assert opts[product]["template_pack"] == {"product": product, "version": "v1"}


def test_product_without_pack_has_none():
    assert packs.default_for("DSM") is None


@pytest.mark.parametrize("code", ["SOC", "IRE"])
def test_pack_files_match_design_templates(code):
    """平台副本与 design/templates 首稿逐字一致（改内容先改 design/templates 再同步）。"""
    src = REPO / "design" / "templates" / code
    if not src.is_dir():
        pytest.skip("镜像内不带 design/")
    pack = REPO / "products" / "packs" / code
    for f in pack.glob("*.md"):
        assert f.read_bytes() == (src / f.name).read_bytes(), f.name
