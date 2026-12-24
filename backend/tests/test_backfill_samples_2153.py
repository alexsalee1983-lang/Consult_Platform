"""六期 #2153：专家认可后补清单（#1539）的虚拟样例与评测题校验（总成 v3.5 6.5、6.0 第 3 条 D2）。"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from app.core.yamlx import yaml_load
from app.kb import meta
from app.kb.files import parse_entry
from app.project import quality
from app.services import guard
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_backfill"
EVAL = ROOT / "knowledge/eval/backfill_list.yaml"
CUSTOMERS = ("BANK-A", "GRID-B", "MFG-C")
CATS = ("practice", "golden", "benchmark")
STATES = ("pending", "endorsed", "withdrawn")


def _entries() -> dict:
    return {p.stem: parse_entry(p.read_text(encoding="utf-8")) for p in sorted(DIR.glob("*.md")) if p.stem != "README"}


def _states() -> list[dict]:
    return yaml_load(Path(DIR / "states.yaml").read_text(encoding="utf-8"))


def _category(e) -> str:
    """需专家认可的三类：GLD 黄金样例；非公开来源 BMK 基准数据（#1240）；其余推断为公司做法的（PIT 不在样例里，#1848）。"""
    kind = meta.derive_kind(e.meta.doc_type, e.content.source_type)
    if kind == "golden":
        return "golden"
    if kind == "practice":
        return "benchmark" if e.meta.doc_type == "BMK" else "practice"
    return ""


def _in_list(category: str, events: list[str]) -> list[bool]:
    """参考口径：三类里已发布待认可或认可后撤回在清单上，认可后消失；干扰项永不在。"""
    out, on = [], False
    for ev in events:
        on = bool(category) and {"发布标待认可": True, "撤回认可": True, "专家认可": False}.get(ev, on)
        out.append(on)
    return out


def test_samples_parse_and_cover_three_kinds_three_states() -> None:
    es, st = _entries(), _states()
    assert set(es) == {s["key"] for s in st}
    for s in st:
        e = es[s["key"]]
        assert e.key == s["key"] and _category(e) == s["category"], s["key"]
        assert _in_list(s["category"], s["events"])[-1] is s["in_list"], s["key"]
    real = [s for s in st if s["category"]]
    assert len(real) >= 9 and Counter(s["category"] for s in real) == Counter({c: 3 for c in CATS})
    for c in CATS:
        assert {s["state"] for s in real if s["category"] == c} == set(STATES), c
    assert any(not s["category"] for s in st)          # 有干扰项


def test_samples_virtual_clean_no_raw_customer_text() -> None:
    for k, e in _entries().items():
        visible = f"{e.title}\n{e.content.summary}\n{e.content.body}"
        assert not any(c in visible for c in CUSTOMERS), k        # 客户代号只在来源说明
        assert "虚拟" in e.content.source_detail or "测试用" in e.content.source_detail, k
    for f in DIR.iterdir():
        t = f.read_text(encoding="utf-8")
        assert not guard.check(t).blocked, f.name
        assert quality.qualification_hits(t) == 0, f.name


def test_backfill_eval_cases() -> None:
    cases = yaml_load(EVAL.read_text(encoding="utf-8"))
    es, st = _entries(), {s["key"]: s for s in _states()}
    assert len(cases) >= 6 and len({c["id"] for c in cases}) == len(cases)
    assert {c["check"] for c in cases} == {"scope", "vanish", "no_raw"}
    for cat, n in Counter(c["category"] for c in cases).items():
        assert cat in CATS and n >= 2, cat
    assert set(Counter(c["category"] for c in cases)) == set(CATS)
    for c in cases:
        x = c["expect"]
        if c["check"] in ("scope", "vanish"):
            keys = c["given"]["keys"]
            assert all(k in es for k in keys), c["id"]
            if c["check"] == "scope":
                want = [k for k in keys if st[k]["in_list"]]
            else:
                (k,) = keys
                steps = _in_list(st[k]["category"], c["given"]["events"])
                assert steps == x["steps"], c["id"]
                want = [k] if steps[-1] else []
            assert x["in_list"] == want, c["id"]
        else:
            text = c["given"]["text"]
            assert not guard.check(text).blocked, c["id"]
            dirty = any(w in text for w in x["must_not"])
            assert x["accept"] is not dirty, c["id"]
            assert x["accept"] or x["reason"], c["id"]
    assert any(c["check"] == "vanish" and c["expect"]["in_list"] == [] for c in cases)


def test_backfill_terms() -> None:
    files = [*DIR.iterdir(), EVAL]
    assert not _hits(files, _banned())
