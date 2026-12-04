"""五期 B55：知识健康三维打分（够不够 / 新不新 / 靠不靠谱）与近期可写率（docs/知识中心整体架构.md 4.1、12.1、12.4）。
只用虚拟条目与合成本体；阈值读 knowledge/controls/health_rules_v1.yaml。"""
from datetime import date, timedelta

import pytest

from app.core.db import SessionLocal
from app.kb import health_dims as hd
from app.kb import ontology as on
from app.main import app
from app.models import KbChunk, KbVersion

from .conftest import create_user, logged_in_client
from .test_kb_readiness import _item

D = (on.Domain("GOV", "治理"), on.Domain("MON", "监测"), on.Domain("IRR", "响应"))
ONTO = on.Ontology("t", D, {
    "X.A.01": on.Control("X.A.01", "X", "GOV", (), ("a", "b")),
    "X.A.02": on.Control("X.A.02", "X", "GOV", (), ("a",)),
    "X.M.01": on.Control("X.M.01", "X", "MON", (), ("a", "b")),
})


@pytest.fixture(scope="module")
def rules() -> hd.Rules:
    return hd.load_rules()


def _sel(cid: str, cps: tuple[str, ...], required: bool = True, tools: tuple[str, ...] = (),
         practice: bool = False, weight: float = 1) -> on.Selected:
    return on.Selected(cid, required, weight, cps, tools, practice)


def test_repo_rules_file(rules):
    assert rules.version == "r1" and rules.recent_days == 90 and rules.recall_sample == 5
    assert rules.thresholds == {"enough": (85, 65), "fresh": (95, 85), "reliable": (75, 55)}
    assert rules.grade_weight == {"candidate": 0.5, "usable": 0.8, "recommended": 1.0}
    assert rules.single_source_factor == 0.8


def test_rules_rejects_bad_thresholds():
    raw = {"version": "r9", "thresholds": {"enough": {"green": 60, "orange": 70}, "fresh": {"green": 95, "orange": 85},
                                           "reliable": {"green": 75, "orange": 55}},
           "grade_weight": {"candidate": 0.5, "usable": 0.8, "recommended": 1.0},
           "tool_doc_types": {t: [] for t in on.TOOLS}}
    with pytest.raises(ValueError, match="thresholds.enough"):
        hd.parse_rules(raw)
    with pytest.raises(ValueError, match="version"):
        hd.parse_rules({**raw, "version": ""})


def test_bases_recall_by_item_and_dims(rules):
    items = [
        hd.ItemRow(controls=("X.A.01.A",), doc_type="TPL", grade="recommended"),            # 只覆盖检查点 a；整改建议模板
        hd.ItemRow(controls=("X.A.01",), doc_type="MTD", grade="usable", fresh=False,        # 取不到：不计入任何一维
                   retrievable=False),
        hd.ItemRow(controls=("X.A.02",), doc_type="MTD", grade="usable", single_source=True, kind="practice",
                   tags=("评分锚定",)),
        hd.ItemRow(controls=("X.A.02",), doc_type="PIT", grade="candidate", fresh=False),
        hd.ItemRow(controls=("NOT.IN.ONTO",), grade="recommended"),
    ]
    b = hd.bases(ONTO, {"X.A.01", "X.A.02", "X.M.01"}, items, ["X.M.01", "x.a.02 "], rules)
    a1, a2, m1 = b["X.A.01"], b["X.A.02"], b["X.M.01"]
    assert a1["checkpoints"] == {"a": True, "b": False} and a1["items"] == 1
    assert a1["tools"] == ["整改建议模板"] and a1["fresh"] == 100 and a1["reliable"] == 100
    assert a2["checkpoints"] == {"a": True} and a2["practice"] is True
    assert set(a2["tools"]) == {"评分锚定", "发现初判", "题库"}
    assert a2["fresh"] == 50 and a2["reliable"] == round(100 * (0.8 * 0.8 + 0.5) / 2, 2)
    assert m1 == {"checkpoints": {"a": False, "b": False}, "tools": ["题库"], "practice": False, "items": 0,
                  "void_basis": False, "fresh": 0.0, "reliable": 0.0}


def _base(enough_all: bool, fresh: float, reliable: float, tools: tuple[str, ...] = (), void: bool = False) -> dict:
    return {"checkpoints": {"a": enough_all, "b": enough_all}, "tools": list(tools), "practice": False,
            "fresh": fresh, "reliable": reliable, "void_basis": void, "items": 1}


def test_cells_worst_dim_cap_and_red_levels(rules):
    view = on.View("X", (_sel("X.A.01", ("a", "b")), _sel("X.M.01", ("a", "b"), required=False)))
    # GOV 全绿；MON 够不够 100 但新不新 90（橙）、靠不靠谱 60（橙）：同为橙取分低的靠不靠谱
    base = {"X.A.01": _base(True, 100, 90), "X.M.01": _base(True, 90, 60)}
    c = hd.cells(ONTO, view, base, rules, recent=False)
    assert c["IRR"] == {"status": "na"}
    assert c["GOV"]["status"] == "green" and c["GOV"]["score"] == 90 and c["GOV"]["worst"] == "reliable"
    assert c["MON"]["status"] == "orange" and c["MON"]["worst"] == "reliable" and c["MON"]["score"] == 60
    # 颜色先于分数：够不够 70（橙）比新不新 90（橙）分低，但新不新 80 是红 → 新不新最差
    c = hd.cells(ONTO, view, {**base, "X.A.01": _base(True, 80, 90)}, rules, recent=False)
    assert c["GOV"]["status"] == "red" and c["GOV"]["worst"] == "fresh" and c["GOV"]["red_level"] == "weak"
    assert c["GOV"]["blocked_reasons"] == []


def test_required_missing_caps_orange_or_blocks_when_recent(rules):
    view = on.View("X", (_sel("X.A.01", ("a", "b"), tools=("题库",)), _sel("X.A.02", ("a",), weight=9)))
    base = {"X.A.01": {**_base(True, 100, 100), "checkpoints": {"a": True, "b": False}},
            "X.A.02": {**_base(True, 100, 100), "checkpoints": {"a": True}}}
    # 三维：够不够 = (1/3×1 + 1×9)/10 ≈ 93 绿，但必填缺 → 封顶橙
    c = hd.cells(ONTO, view, base, rules, recent=False)["GOV"]
    assert c["dims"]["enough"] == 93 and c["status"] == "orange"
    assert c["required_missing"] == ["X.A.01.b", "X.A.01:题库"] and c["required_missing_count"] == 2
    c = hd.cells(ONTO, view, base, rules, recent=True)["GOV"]
    assert c["status"] == "red" and c["red_level"] == "blocked" and c["blocked_reasons"] == ["recent_required_missing"]


def test_void_basis_blocks(rules):
    view = on.View("X", (_sel("X.A.02", ("a",)),))
    c = hd.cells(ONTO, view, {"X.A.02": {**_base(True, 100, 100), "checkpoints": {"a": True}, "void_basis": True}},
                 rules, recent=False)["GOV"]
    assert c["status"] == "red" and c["red_level"] == "blocked" and c["void_basis"] == ["X.A.02"]


def test_writable_rates_recent_and_fallback():
    def es(prod, ind, reds):
        return {"product": prod, "industry": ind, "chapters": [{"red": r} for r in reds]}

    sets = [es("SOC", "银行", [False, True]), es("SOC", "电力", [False, False, False]), es("IRE", "", [True, False])]
    out = {r["product"]: r for r in hd.writable_rates(["SOC", "IRE", "DSM"], sets, [("SOC", "城商行"), ("SOC", "电网")])}
    assert out["SOC"] == {"product": "SOC", "basis": "recent", "recent_projects": 2, "chapters": 5, "writable": 4,
                          "rate": 80}
    assert out["IRE"]["basis"] == "all" and out["IRE"]["rate"] == 50
    assert out["DSM"]["rate"] is None and out["DSM"]["chapters"] == 0


def test_item_rows_from_db_recall_and_freshness():
    with SessionLocal() as db:
        ok = _item(db, "hd-ok", doc_type="TPL")
        nochunk = _item(db, "hd-nochunk")
        old = _item(db, "hd-old", doc_type="SRC", layer="L4")
        gone = _item(db, "hd-gone", retired=True)
        for it in (ok, nochunk, old, gone):
            it.control_ids = ["HD.T.01"]
        for it in (ok, old):
            db.add(KbChunk(version_id=it.current_version_id, seq=0, text="片段"))
        v = db.get(KbVersion, old.current_version_id)
        v.ref_status, v.review_date = "repealed", date.today() - timedelta(days=1)
        db.commit()
        rows = [r for r in hd._item_rows(db, date.today()) if r.controls == ("HD.T.01",)]
    assert len(rows) == 4
    by = {(r.doc_type, r.retrievable, r.fresh, r.void_basis) for r in rows}
    assert ("TPL", True, True, False) in by           # 有切块、现行
    assert ("MTD", False, True, False) in by          # 没切块：取不到
    assert ("SRC", True, False, True) in by           # 依据已废止且无替代：不新、⛔
    assert ("MTD", False, False, False) in by         # 已下线：取不到（无现行版本的不算新）


def test_health_dims_api():
    c = logged_in_client(app, create_user(("consultant",)))
    try:
        r = c.get("/api/kb/health-dims")
    finally:
        c.close()
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rules_version"] == "r1" and len(body["domains"]) == 12 and body["errors"] == []
    assert {"SOC", "IRE"} <= set(body["cells"])
    soc = body["cells"]["SOC"]
    assert set(soc) == {d["key"] for d in body["domains"]}
    live = [x for x in soc.values() if x["status"] != "na"]
    assert live and all(0 <= x["score"] <= 100 and x["status"] in ("green", "orange", "red") for x in live)
    assert {w["product"] for w in body["writable"]} == set(body["cells"])
