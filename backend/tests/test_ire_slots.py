"""五期 C25：IRE 关键章节槽位规格 v0（公开方法版，全部待专家 zj2 复核），与 SOC 同口径。

- D3～D8 每份走交付链的交付件都有槽位（facts → D3、draft → D4、design_doc → D5、policy → D6、roadmap → D7、briefing → D8）；
- 章号与本交付件 outline 对齐（IRE 的 D4 有大纲，与黄金样例条目 slot 字段同一写法，例 IRE.D4.ch3）；
- v0 全部 expert_review: pending、required: false；每章至少一个方法或模板类槽位；
- D4 的差距一章（ch4，含事件报告与通报符合性）有依据类槽位（SRC / REF，就绪度依据类 ≥95% 的口径）；
- baseline 有银行、电力的行业依据（industry_basis），与 SOC 同口径。
"""
from __future__ import annotations

from collections import defaultdict

from app.kb import meta
from app.products import config

BASIS_TYPES = {"SRC", "REF"}
METHOD_TYPES = {"MTD", "TPL", "GLD", "RAR", "POL"}
STEP_OF = {"D3": "facts", "D4": "draft", "D5": "design_doc", "D6": "policy", "D7": "roadmap", "D8": "briefing"}


def _chapters(step_key: str) -> dict[str, list[dict]]:
    step = next(s for s in config.product("IRE").chain if s.key == step_key)
    by: dict[str, list[dict]] = defaultdict(list)
    for s in step.slots:
        by[s["chapter"]].append(s)
    return by


def test_ire_d3_to_d8_slots_follow_outline():
    assert not config.validate()
    outlines = {d.code: d.outline for d in config.product("IRE").deliverables}
    for code, step_key in STEP_OF.items():
        by = _chapters(step_key)
        assert len(by) >= 3, code                                    # 至少覆盖三章
        for key, slots in by.items():
            assert meta.SLOT_RE.match(key) and key.startswith(f"IRE.{code}.ch"), key
            assert 1 <= int(key.rsplit("ch", 1)[1]) <= len(outlines[code]), key
            assert all(s["expert_review"] == "pending" and s["required"] is False for s in slots), key
            assert all(s["type"] in meta.DOC_TYPES for s in slots), key
        assert all({s["type"] for s in slots} & METHOD_TYPES for slots in by.values()), code


def test_ire_d4_d5_cover_every_chapter():
    outlines = {d.code: d.outline for d in config.product("IRE").deliverables}
    for code in ("D4", "D5"):
        assert sorted(_chapters(STEP_OF[code])) == [f"IRE.{code}.ch{i}" for i in range(1, len(outlines[code]) + 1)]


def test_ire_d4_gap_chapter_has_basis_slot():
    d4 = _chapters("draft")
    assert {s["type"] for s in d4["IRE.D4.ch4"]} & BASIS_TYPES


def test_ire_industry_basis_bank_power():
    ib = config.product("IRE").industry_basis
    assert ib.get("银行") and ib.get("电力")


def test_ire_slots_reach_snapshot():
    snap = config.compose_codes("IRE")
    draft = next(s for s in snap["chain"] if s["key"] == "draft")
    assert draft["slots"] and all(s["chapter"].startswith("IRE.D4.") for s in draft["slots"])


def test_ire_power_basis_slots_program_verifiable() -> None:
    """#899（照 #855）：IRE × 电力 × CN 依据层槽位只收 SRC（平台原文核验即可变绿）；REF 要专家认可，不放进依据层槽位。"""
    import yaml

    doc = yaml.safe_load((config.catalog_dir() / "products" / "ire.yaml").read_text(encoding="utf-8"))
    slots = [s for step in doc["chain"] for s in step.get("slots") or ()
             if s.get("layer") == "依据" and "电力" in (s.get("scope") or {}).get("industries", ())]
    assert len(slots) == 5 and all(s["type"] == "SRC" for s in slots), [(s["id"], s["type"]) for s in slots]
