"""六期 A218（#1511）、A19/B34（#1918 加 DSM、#1921 加 ISO）：SOC / IRE / DSM / ISO 产品模板包 v1 导入公司模板库——列表、版本记录、三类预览、新立项默认关联 v1。"""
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
    for code in ("SOC", "IRE", "DSM", "ISO"):
        cur = by[code]["current"]
        assert cur["version"] == "v1" and cur["status"] == "active" and cur["status_name"] == "已生效"
        assert cur["expert_pending"] is True and cur["expert_review"] == "pending"


def test_version_record_has_first_edition_and_source(km):
    for code in ("SOC", "IRE"):
        vs = km.get(f"/api/settings/template-packs/{code}").json()["versions"]
        assert vs[0]["label"] == "v1 首版" and vs[0]["date"] == "2026-12-15"
        assert vs[0]["source"] == "统筹首稿 · 通用模型补"


def test_iso_version_record(km):
    """#1921：ISO 模板包 v1 由开发线 2 起草，版本记录写明日期与来源。"""
    vs = km.get("/api/settings/template-packs/ISO").json()["versions"]
    assert vs[0]["label"] == "v1 首版" and vs[0]["date"] == "2026-12-21"
    assert vs[0]["source"] == "开发线 2 首稿 · 通用模型补"


def test_dsm_version_record(km):
    """#1918：DSM 模板包 v1 由开发线 2 起草，版本记录写明日期与来源。"""
    vs = km.get("/api/settings/template-packs/DSM").json()["versions"]
    assert vs[0]["label"] == "v1 首版" and vs[0]["date"] == "2026-12-21"
    assert vs[0]["source"] == "开发线 2 首稿 · 通用模型补"


@pytest.mark.parametrize("code", ["SOC", "IRE", "DSM", "ISO", "NSG"])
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


@pytest.mark.parametrize("product", ["SOC", "IRE", "DSM", "ISO", "NSG"])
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
    assert packs.default_for("TRN") is None


@pytest.mark.parametrize("code", ["SOC", "IRE", "DSM", "ISO", "NSG"])
def test_pack_files_match_design_templates(code):
    """平台副本与 design/templates 首稿逐字一致（改内容先改 design/templates 再同步）。"""
    src = REPO / "design" / "templates" / code
    if not src.is_dir():
        pytest.skip("镜像内不带 design/")
    pack = REPO / "products" / "packs" / code
    for f in pack.glob("*.md"):
        assert f.read_bytes() == (src / f.name).read_bytes(), f.name


def test_dsm_pack_boundary_and_virtual_client():
    """#1918：DSM 包只用虚拟客户，不出现评估、认证、成熟度等级结论或重要数据认定用语（contract 质量门 no-assessment-claim）。"""
    import yaml
    gate = next(g for g in yaml.safe_load((REPO / "products" / "dsm.yaml").read_text(encoding="utf-8"))["gates"]
                if g["id"] == "no-assessment-claim")
    pack = REPO / "products" / "packs" / "DSM"
    files = sorted(pack.glob("*.md"))
    assert len(files) == 8   # 六期 C16 续（#2136）加 06
    for f in files:
        text = f.read_text(encoding="utf-8")
        hits = [t for t in gate["terms"] if t in text]
        assert not hits, (f.name, hits)
        assert "人日" not in text and "标准档" not in text and "严格档" not in text, f.name
    assert any(f.name.startswith("BANK-A-") for f in files)


def test_iso_pack_boundary_and_virtual_client():
    """#1921：ISO 包只用虚拟客户，不承诺或暗示认证结果（iso.yaml 质量门 no-cert-promise），SoA 覆盖附录 A 93 项口径。"""
    import yaml
    gate = next(g for g in yaml.safe_load((REPO / "products" / "iso.yaml").read_text(encoding="utf-8"))["gates"]
                if g["id"] == "no-cert-promise")
    pack = REPO / "products" / "packs" / "ISO"
    files = sorted(pack.glob("*.md"))
    assert len(files) == 8   # 六期 C16 续（#2136）加 06
    for f in files:
        text = f.read_text(encoding="utf-8")
        hits = [t for t in gate["terms"] if t in text]
        assert not hits, (f.name, hits)
        assert "人日" not in text and "标准档" not in text and "严格档" not in text, f.name
    assert any(f.name.startswith(("BANK-A-", "GRID-B-", "MFG-C-")) for f in files)
    meta = (pack / "pack.yaml").read_text(encoding="utf-8")   # 统筹初审：禁用词扫描覆盖 pack.yaml
    assert not [w for w in ("标准档", "严格档", "哪一档", "人日") if w in meta]
    assert "93" in (pack / "05-报告框架与汇报大纲.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("code", ["SOC", "IRE"])
def test_soc_ire_kickoff_plan_closing_outline_c16(km, code):
    """六期 C16 续（#2133）：SOC / IRE 包补 06 启动、方案与结项材料大纲；待确认事项 A～G 全组、预判问答、取舍决策卡、不越资质边界。"""
    files = km.get(f"/api/settings/template-packs/{code}").json()["files"]
    f06 = next(f for f in files if f["key"] == "06")
    r = km.get(f"/api/settings/template-packs/{code}/files/06")
    assert r.status_code == 200, r.text
    text = r.json()["text"]
    assert f06["title"] == "启动、方案与结项材料大纲" and code in text[:40]
    for g in "ABCDEFG":
        assert f"| {g} |" in text, g
    for kw in ("启动会 PPT 大纲", "预判问答", "取舍决策卡", "方案评审 PPT 大纲", "不构成测评结论"
               if code == "IRE" else "不出具等保测评、密评或认证结论"):
        assert kw in text, kw
    assert text.count("预判问答") >= (3 if code == "SOC" else 2)
    for bad in ("人日", "标准档", "严格档", "回收与汇总"):
        assert bad not in text, bad


_C16_BOUNDARY = {"ISO": "不代为申请认证", "NSG": "不出具等级保护测评", "DSM": "不出具数据安全评估意见"}


@pytest.mark.parametrize("code", ["ISO", "NSG", "DSM"])
def test_iso_nsg_dsm_onsite_interview_and_kickoff_outline_c16(km, code):
    """六期 C16 续（#2136）：ISO / NSG / DSM 包按 v3.5 现场调研口径补 03（速记五标签、收尾、事实确认表），并补 06 启动、方案与结项材料大纲。"""
    import yaml
    t03 = km.get(f"/api/settings/template-packs/{code}/files/03").json()["text"]
    for kw in ("待追问·转其他部门", "速记 → 要点 → 事实清单 → 事实确认表", "属实 / 有出入 / 补证据", "不出访谈纪要"):
        assert kw in t03, kw
    assert "整理访谈纪要" not in t03 and "| 客户意见 |" not in t03
    files = km.get(f"/api/settings/template-packs/{code}").json()["files"]
    f06 = next(f for f in files if f["key"] == "06")
    assert f06["title"] == "启动、方案与结项材料大纲" and f06["level"] == "审"
    r = km.get(f"/api/settings/template-packs/{code}/files/06")
    assert r.status_code == 200, r.text
    text = r.json()["text"]
    assert code in text[:20]
    for g in "ABCDEFG":
        assert f"| {g} |" in text, g
    for kw in ("启动会 PPT 大纲", "取舍决策卡", "方案评审 PPT 大纲", "差距确认会预判问答", _C16_BOUNDARY[code]):
        assert kw in text, kw
    assert text.count("预判问答") >= 3
    terms = [t for g in yaml.safe_load((REPO / "products" / f"{code.lower()}.yaml").read_text(encoding="utf-8"))["gates"]
             for t in g.get("terms", [])]
    for bad in (*terms, "人日", "标准档", "严格档", "回收与汇总", "待评审", "交付顾问", "项目负责人"):
        assert bad not in text and bad not in t03, bad
