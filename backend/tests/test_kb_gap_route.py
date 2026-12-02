"""五期 A64：知识健康缺格状态（自动获取中 / 等专家 / 等成稿 / 等项目沉淀），按资料类型分流。只用虚拟条目。"""
import yaml
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import gap_pool, gap_route
from app.kb import readiness as rd
from app.models import KbGap

from .test_kb_readiness import PREFIX, _item


def test_kind_and_wait_rules():
    assert gap_route.kind_of("SRC") == gap_route.kind_of("", "L4") == gap_route.kind_of(need="标准") == "basis"
    assert gap_route.kind_of("TPL") == gap_route.kind_of("POL") == "template"
    assert gap_route.kind_of("GLD") == gap_route.kind_of(need="样例") == "case"
    assert gap_route.kind_of("PIT") == gap_route.kind_of() == "practice"
    assert gap_route.wait_of("ready") == ""
    assert gap_route.wait_of("candidate", doc_type="SRC") == gap_route.wait_of("recheck") == "expert"
    assert gap_route.wait_of("missing", need="法规") == "auto"
    assert gap_route.wait_of("missing", need="样例") == gap_route.wait_of("retired", doc_type="CAS") == "draft"
    assert gap_route.wait_of("missing", doc_type="TPL") == gap_route.wait_of("missing") == "expert"
    assert gap_route.wait_of("missing", "unavailable", need="法规") == "project"


def test_readiness_slots_carry_wait(tmp_path):
    keys = {k: PREFIX + "w-" + k for k in ("ok", "cand", "law", "sample", "none", "gone-cas", "nosrc")}
    with SessionLocal() as db:
        _item(db, "w-ok")
        _item(db, "w-cand", status="in_review")
        _item(db, "w-gone-cas", doc_type="CAS", retired=True)
        for k, need, plan in (("law", "法规", ""), ("sample", "样例", ""), ("nosrc", "标准", gap_pool.UNAVAILABLE)):
            if db.scalar(select(KbGap).where(KbGap.gap_key == keys[k])) is None:
                db.add(KbGap(gap_key=keys[k], need=need, plan=plan, status="open"))
        db.commit()
    p = tmp_path / "w.yaml"
    p.write_text(yaml.safe_dump({"product": "SOC", "chapters": [
        {"id": "W1", "step": "facts", "title": "t", "expect": list(keys.values())[:4]},
        {"id": "W2", "step": "facts", "title": "t", "expect": list(keys.values())[4:]}]}), encoding="utf-8")
    with SessionLocal() as db:
        out = rd.matrix(db, [p])
    assert out["errors"] == []
    slots = [s for ch in out["evalsets"][0]["chapters"] for s in ch["slots"]]
    assert [s["wait"] for s in slots] == ["", "expert", "auto", "draft", "expert", "draft", "project"]
