"""五期 A64②：就绪度按分级加权（AI 基线 0.5 / 专家认可 0.8 / 多项目验证 1）、必填槽位空即红、
产品 × 外部公共 / 公司方法 / 公司实践三层总览（design/screens/25 号示意“总体 · 能不能接项目”）。只用虚拟条目。"""
import yaml

from app.core.db import SessionLocal
from app.kb import readiness as rd

from .test_kb_readiness import PREFIX, _item


def _grade(db, item, grade: str) -> None:
    item.grade = grade
    db.commit()


def test_weighted_red_and_layers(tmp_path):
    k = {n: PREFIX + "wt-" + n for n in ("src", "tpl", "pit", "gld", "pit2", "mtd")}
    with SessionLocal() as db:
        _grade(db, _item(db, "wt-src", doc_type="SRC", layer="L4"), "recommended")
        _grade(db, _item(db, "wt-tpl", doc_type="TPL"), "usable")
        _grade(db, _item(db, "wt-pit", doc_type="PIT"), "candidate")
        _grade(db, _item(db, "wt-pit2", doc_type="PIT"), "recommended")
        _grade(db, _item(db, "wt-mtd", doc_type="MTD"), "recommended")
        # wt-gld 不建：案例缺格
    p = tmp_path / "wt.yaml"
    p.write_text(yaml.safe_dump({"product": "SOC", "industry": "银行", "chapters": [
        {"id": "C1", "step": "gap", "title": "依据与方法", "expect": [k["src"], k["tpl"], k["pit"]]},
        {"id": "C2", "step": "design_doc", "title": "样例", "expect": [k["gld"], k["pit2"], k["mtd"]],
         "required": [k["pit2"]]}]}), encoding="utf-8")
    with SessionLocal() as db:
        out = rd.matrix(db, [p])
    es = out["evalsets"][0]
    c1, c2 = es["chapters"]
    s = {x["key"]: x for c in (c1, c2) for x in c["slots"]}
    assert (s[k["src"]]["tier"], s[k["tpl"]]["tier"], s[k["pit"]]["tier"], s[k["gld"]]["tier"]) == (
        "public", "method", "practice", "practice")
    assert (s[k["src"]]["weight"], s[k["tpl"]]["weight"], s[k["pit"]]["weight"], s[k["gld"]]["weight"]) == (1.0, 0.8, 0.5, 0)
    assert c1["weighted"] == round((1 + 0.8 + 0.5) / 3, 4)
    assert c1["readiness"] == 1.0                     # 不加权的口径不变（四格目标仍用它）
    assert c1["red"] is False                         # 没写 required：全部必填，都就绪
    assert c2["red"] is False                         # 只有 pit2 必填且就绪；缺的 gld 选填，不红
    assert s[k["gld"]]["required"] is False and s[k["pit2"]]["required"] is True
    assert es["layers"] == {"public": 1.0, "method": round((0.8 + 1) / 2, 4), "practice": round((0.5 + 0 + 1) / 3, 4)}
    assert es["red"] == 0
    prod = next(x for x in out["products"] if x["product"] == "SOC")
    assert prod["layers"] == es["layers"] and prod["red"] == 0 and prod["chapters"] == 2


def test_required_empty_is_red(tmp_path):
    with SessionLocal() as db:
        _item(db, "wr-a")
        _item(db, "wr-b")
    p = tmp_path / "wr.yaml"
    p.write_text(yaml.safe_dump({"product": "IRE", "chapters": [
        {"id": "R1", "step": "gap", "title": "t", "expect": [PREFIX + "wr-a", PREFIX + "wr-b", PREFIX + "wr-none"]}]}),
        encoding="utf-8")
    with SessionLocal() as db:
        out = rd.matrix(db, [p])
    ch = out["evalsets"][0]["chapters"][0]
    assert ch["red"] is True and out["evalsets"][0]["red"] == 1
    assert next(x for x in out["products"] if x["product"] == "IRE")["red"] == 1
