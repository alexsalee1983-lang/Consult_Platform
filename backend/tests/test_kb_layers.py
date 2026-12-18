"""六期 O7（#1584，总成 v3.5 6.0 第 2 条 D4）：知识层常量统一——依据、方法、实践、样例四层 + 行业参考，只在 meta 一处定义。"""
from app.kb import meta, panorama, reconcile, trial_calibration
from app.project import kb_writable


def test_four_layers_plus_industry_one_place():
    assert tuple(meta.KNOWLEDGE_LAYERS) == ("依据", "方法", "实践", "样例", "行业参考")
    assert meta.INDUSTRY_LAYER == "行业参考"
    owned = [t for ts in meta.KNOWLEDGE_LAYERS.values() for t in ts]
    assert sorted(owned) == sorted(meta.DOC_TYPES)            # 每个类型恰在一层
    assert len(owned) == len(set(owned))


def test_layer_of_by_type_and_kind():
    lo = meta.layer_of
    assert lo("SRC") == lo("REF") == lo("ENF") == "依据"
    assert lo("POL") == lo("MTD") == lo("TPL") == "方法"      # POL 方法层
    assert lo("PIT") == lo("CAS") == lo("OBJ") == "实践"
    assert lo("GLD") == "样例"                                 # GLD 样例层
    assert lo("BMK") == lo("RAR") == "行业参考"                # BMK / RAR 行业参考
    assert lo("TPL", "practice") == "实践"
    assert lo("CAS", "golden") == "样例"
    assert lo("REF", "industry") == "行业参考"
    assert lo("XXX") == "方法"


def test_consumers_use_meta():
    assert panorama.LAYERS == tuple(meta.KNOWLEDGE_LAYERS)
    assert panorama.layer_of is meta.layer_of
    assert trial_calibration.LAYERS == meta.TRUST_ADJUSTABLE_LAYERS
    assert "依据" not in trial_calibration.LAYERS and "样例" in trial_calibration.LAYERS
    assert kb_writable.LAYER_OF["GLD"] == "样例" and kb_writable.LAYER_OF["BMK"] == "行业参考"
    assert set(reconcile.SLOT_LAYER) == set(meta.KNOWLEDGE_LAYERS)
    assert reconcile.SLOT_LAYER["样例"] == "sample" and reconcile.SLOT_LAYER["行业参考"] == "industry"


def test_rules_cover_all_layers():
    rules = reconcile.load_rules()
    assert set(rules.trusted_grades) == set(meta.KNOWLEDGE_LAYERS)


def test_per_layer_tables_cover_all_layers():
    from app.agents import chat_help
    from app.kb import month_plan
    for table in (reconcile.FILL, reconcile.HOURS, reconcile.PAGE_FILL, month_plan.HOURS):
        assert set(table) == set(meta.KNOWLEDGE_LAYERS)
    assert set(chat_help.LAYER_NAMES) == set(meta.KNOWLEDGE_LAYERS) - {"依据"}
