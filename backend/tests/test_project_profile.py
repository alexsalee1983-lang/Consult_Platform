"""五期 A56：“只有你知道的”进产品配置 + 项目画像。

依据 docs/交付链人机分工与页面.md 第六节 2、第七节 1：每个交付件要人补的字段由产品配置 inputs.ask 声明；
立项与 D1 一次收齐成项目画像，D5、D7、D8 自动带入，只在缺项或有变化时问。
"""
import json
from pathlib import Path

import pytest
import yaml
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Project
from app.products import config as product_config
from app.project import profile

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project

REPO = Path(__file__).resolve().parents[2]
PRODUCTS = ["soc", "ire", "dsm", "iso", "nsg"]
PROFILE = {"headcount_cap": "编制上限", "budget": "预算区间与周期", "existing_tools": "现有工具",
           "approved_projects": "已立项项目", "audience": "汇报对象与关注点", "avoid_topics": "回避话题"}


def _prod(stem: str):
    out: list[str] = []
    p = product_config.parse_product(REPO / "products" / f"{stem}.yaml", out)
    assert p is not None and not out, out
    return p


@pytest.mark.parametrize("stem", PRODUCTS)
def test_profile_items_same_in_every_product(stem: str) -> None:
    """项目画像六项五个产品同名同义；画像项只写进 D5、D7、D8，每项都至少写进一个交付件。"""
    asks = {a.key: a for a in _prod(stem).asks}
    got = {k: a.label for k, a in asks.items() if a.profile}
    assert got == PROFILE
    for a in asks.values():
        assert a.to and a.hint
        if a.profile:
            assert {d for d, _ in a.to} <= {"D5", "D7", "D8"}, a.key
    assert asks["audience"].required and ("D8", "") in asks["audience"].to


def test_product_specific_asks() -> None:
    """示例：ISO D5 风险接受准则；DSM D5 核心业务系统与数据目录；IRE D4 事件时间线中只有顾问知道的部分。"""
    iso, dsm, ire = (_prod(s) for s in ("iso", "dsm", "ire"))
    assert next(a for a in iso.asks if a.key == "risk_acceptance").to == (("D5", "风险评估方法与准则"),)
    assert next(a for a in dsm.asks if a.key == "core_systems").to == (("D5", "数据资产梳理"),)
    t = next(a for a in ire.asks if a.key == "timeline_known")
    assert t.to == (("D4", "事件经过与时间线"),) and t.required and not t.profile
    assert "不贴数据样本" in next(a for a in dsm.asks if a.key == "core_systems").hint   # 红线 3


def test_ask_section_must_be_in_outline(tmp_path: Path) -> None:
    data = yaml.safe_load((REPO / "products" / "soc.yaml").read_text(encoding="utf-8"))
    data["inputs"]["ask"][0]["to"] = {"D5": "不存在的章", "D9": ""}
    f = tmp_path / "soc.yaml"
    f.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    out: list[str] = []
    product_config.parse_product(f, out)
    assert any("不在该交付件大纲里" in x for x in out) and any("D9" in x for x in out)


@pytest.fixture()
def proj():
    code = _new_project()
    user = create_user(("consultant",), {code: "manager"})
    c = logged_in_client(app, user)
    yield code, c
    c.__exit__(None, None, None)


def _url(code: str) -> str:
    return f"/api/projects/{code}/profile"


def test_collect_once_then_carried_into_d5_d7_d8(proj):
    code, c = proj
    setup = c.get(_url(code)).json()                         # 立项页：只问项目画像
    assert [f["key"] for f in setup["fields"]] == list(PROFILE)
    assert set(setup["missing"]) == {"headcount_cap", "budget", "audience"}
    assert [f["key"] for f in c.get(_url(code), params={"deliverable": "D1"}).json()["fields"]] == list(PROFILE)
    r = c.put(_url(code), json={"values": {"headcount_cap": "专职 6 人", "budget": "首年 300～500 万",
                                           "audience": "分管副行长，30 分钟"}})
    assert r.status_code == 200 and set(r.json()["changed"]) == {"headcount_cap", "budget", "audience"}
    d5 = c.get(_url(code), params={"deliverable": "D5"}).json()
    assert {f["key"]: f["value"] for f in d5["fields"]} == {"headcount_cap": "专职 6 人", "budget": "首年 300～500 万",
                                                             "existing_tools": ""}
    assert d5["missing"] == []                                # 已在立项时收齐，D5 不再问
    assert next(f for f in d5["fields"] if f["key"] == "headcount_cap")["section"] == "目标运营模型"
    assert c.get(_url(code), params={"deliverable": "D8"}).json()["missing"] == []
    assert c.get(_url(code), params={"deliverable": "D4"}).json() == {"fields": [], "missing": []}
    # 同值再存不算变化
    assert c.put(_url(code), json={"values": {"budget": "首年 300～500 万"}}).json()["changed"] == []
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        block = profile.prompt_block(db, p, "D5")
        assert "编制上限（写进“目标运营模型”）：专职 6 人" in block and "分管副行长" not in block
        assert "分管副行长" in profile.prompt_block(db, p, "D8") and profile.prompt_block(db, p, "D4") == ""
        rows = db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "profile.save")).all()
        assert rows
        for a in rows:                                        # 红线 4：审计不记值
            detail = a.detail if isinstance(a.detail, str) else json.dumps(a.detail, ensure_ascii=False)
            assert "专职" not in detail and "副行长" not in detail


def test_rejects_unknown_and_confidential(proj):
    code, c = proj
    assert c.put(_url(code), json={"values": {"nope": "x"}}).status_code == 422
    r = c.put(_url(code), json={"values": {"existing_tools": "SIEM 管理口令 Abc@12345"}})
    assert r.status_code == 422 and r.json()["detail"]["blocked"] is True
    assert c.get(_url(code)).json()["fields"][2]["value"] == ""


def test_change_marks_using_sections_stale(proj):
    """值改了：用到该项、已有正文、未签署的章标“需更新”；别的章不动。"""
    code, c = proj
    assert c.put(f"{_base(code, 'D5')}/outline", json={"titles": ["设计目标与原则", "目标运营模型"]}).status_code == 200
    for seq in (1, 2):
        assert c.put(f"{_base(code, 'D5')}/sections/{seq}", json={"body": "BANK-A 运营模型草稿"}).status_code == 201
    c.put(_url(code), json={"values": {"headcount_cap": "专职 6 人"}})
    secs = c.get(_base(code, "D5")).json()["sections"]
    assert secs[0]["stale"] == "" and secs[1]["stale"] == profile.STALE
    c.put(_url(code), json={"values": {"budget": "首年 300 万"}})   # 预算写进 D5 不限章
    assert c.get(_base(code, "D5")).json()["sections"][0]["stale"] == profile.STALE


def test_deleted_with_project(proj):
    code, c = proj
    c.put(_url(code), json={"values": {"headcount_cap": "专职 6 人"}})
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert profile.delete_for_project(db, p.id) == 1
        db.commit()
        assert profile.values(db, p) == {}
