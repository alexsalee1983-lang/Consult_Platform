"""六期 A19/B34（#1922）：NSG 产品模板包 v1 与 D1 产品表单。

单独成文件（不改 test_template_packs.py / test_forms.py 的参数表），免得与并行的 ISO 包 PR（#1937）在同一行冲突；
复用两份现有测试的断言函数，口径与 SOC / IRE / DSM 一致。
"""
from pathlib import Path

import pytest
import yaml

from app.project import forms

from . import test_forms as tf
from . import test_template_packs as tp

REPO = Path(__file__).resolve().parents[2]
PACK = REPO / "products" / "packs" / "NSG"
km = tp.km


def test_nsg_listed_v1_active_pending_expert(km):
    by = {p["product"]: p for p in km.get("/api/settings/template-packs").json()["packs"]}
    cur = by["NSG"]["current"]
    assert cur["version"] == "v1" and cur["status"] == "active" and cur["expert_review"] == "pending"


def test_nsg_version_record(km):
    vs = km.get("/api/settings/template-packs/NSG").json()["versions"]
    assert vs[0]["label"] == "v1 首版" and vs[0]["date"] == "2026-12-21"
    assert vs[0]["source"] == "开发线 2 首稿 · 通用模型补"


def test_nsg_three_previews(km):
    tp.test_three_previews_report_questionnaire_interview(km, "NSG")


def test_nsg_new_project_defaults_to_pack_v1():
    tp.test_new_project_defaults_to_pack_v1("NSG")


def test_nsg_pack_files_match_design_templates():
    tp.test_pack_files_match_design_templates("NSG")


def test_nsg_pack_boundary_and_virtual_client():
    """只用虚拟客户；不出测评、认证结论；报告框架覆盖 nsg-sections 质量门要求的 D5 章节与 D4～D8 交付件。"""
    files = sorted(PACK.glob("*.md"))
    assert len(files) == 8   # 六期 C16 续（#2136）加 06
    banned = ("测评结论", "认证结论", "通过等保", "通过测评", "通过认证", "人日", "标准档", "严格档")
    for f in files:
        text = f.read_text(encoding="utf-8")
        hits = [t for t in banned if t in text.replace("不出具测评结论", "").replace("不出具认证结论", "")]
        assert not hits, (f.name, hits)
    # 统筹初审（#1942）：pack.yaml 同扫术语表 T01 禁用词。
    # D1 表单的“客户数据保护安排”固定条款须与基础 D1 逐字一致（test_forms），全仓统一改另开 issue。
    text = (PACK / "pack.yaml").read_text(encoding="utf-8")
    hits = [t for t in banned + ("哪一档",) if t in text]
    assert not hits, ("pack.yaml", hits)
    assert any(f.name.startswith(("BANK-A-", "GRID-B-", "MFG-C-")) for f in files)
    conf = yaml.safe_load((REPO / "products" / "nsg.yaml").read_text(encoding="utf-8"))
    gate = next(g for g in conf["gates"] if g["id"] == "nsg-sections")
    report = (PACK / "05-报告框架与汇报大纲.md").read_text(encoding="utf-8")
    for s in gate["sections"]:
        assert s in report, s
    for d in ("D4", "D5", "D6", "D7", "D8"):
        assert d in report, d


def test_nsg_d1_form_loads_and_renders():
    tf.test_product_forms_load_and_render("nsg", "D1")
    base = {x.key for x in forms.load_form("D1").fields()}
    nsg = {x.key for x in forms.load_form("D1", "NSG").fields()}
    assert {"governance_scope", "planning_horizon"} <= nsg and nsg > base


@pytest.mark.parametrize("key", ["governance_scope", "planning_horizon"])
def test_nsg_d1_product_fields_rendered(key):
    f = forms.load_form("D1", "NSG")
    vals = {x.key: x.example for x in f.fields()}
    text = "\n".join(t + "\n" + b for t, b in forms.render(f, vals))
    example = next(x.example for x in f.fields() if x.key == key)
    assert example.strip().splitlines()[0].strip("- ") in text
