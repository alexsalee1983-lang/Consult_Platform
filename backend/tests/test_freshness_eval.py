"""六期 #2381：保鲜与变化监测（总成 v3.5 6.7）虚拟样例与评测题校验。

校验：yaml 结构、样例与题一一对应、只含虚拟客户、资质用语为 0、无禁用旧词；
并用现有函数核 expect：依据修订 / 废止降级（反例：仍现行不动）、到期续期与按层分流（反例：无异常不进人工卡、未到期不动）、
视角映射换版、条目关系“取代”、在途“依据已换版 · 看勘误”两种选择、已签件不自动改写只出勘误卡、
质量事件“引用已废止依据”（反例：未签不登记）、指标“到期：自动续期 N · 待复核 N”。不改业务代码。
"""
from __future__ import annotations

import json
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_EXPERT
from app.core.yamlx import yaml_load
from app.kb import auto_renew, basis_downgrade as bd, controls, ingest_run, reconcile
from app.main import app
from app.models import Confirmation, KbItem, KbVersion, Project, QualityIncident, User
from app.project import deliverables, kb_impact, loops, quality
from app.project import my_tasks as mt
from app.services import quality_incidents as qi
from tests.conftest import create_user, logged_in_client, user_row
from tests.test_deliverables import _base, _new_project
from tests.test_kb_auto_renew import _feedback
from tests.test_kb_basis_downgrade import _publish as _publish_basis
from tests.test_kb_relation_errata import _publish
from tests.test_pack_terms import _banned, _hits

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_freshness"
EVAL = ROOT / "knowledge/eval/freshness.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
CHECKS = {"basis_change", "expiry", "framework", "relation", "section_choice", "signed", "quality", "metric"}
TAG = uuid.uuid4().hex[:6].upper()


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("frs-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] in CHECKS and h["client"] in CUSTOMERS, p.name
        out[p.stem] = h
    return out


SS = _samples()
CASES = yaml_load(EVAL.read_text(encoding="utf-8"))


def _cases(check: str) -> list[tuple[dict, dict]]:
    return [(c, SS[c["sample"]]["spec"]) for c in CASES if c["check"] == check]


@pytest.fixture(scope="module")
def people():
    return {k: user_row(r) for k, r in {"author": ("knowledge_expert",), "expert": ("knowledge_expert",),
                                        "admin": ("knowledge_admin",)}.items()}


def _cur(doc_id: str) -> KbVersion:
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
        v = db.get(KbVersion, item.current_version_id)
        db.expunge_all()
        return v


def _stale(doc_id: str) -> bool:
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
        v = db.get(KbVersion, item.current_version_id)
        return reconcile.supply_of(item, v, date.today(), reconcile.load_rules()).state == "stale"


def _project_citing(doc_id: str, *, signed: bool = False) -> tuple[str, tuple]:
    code = _new_project()
    member = create_user(("consultant",), {code: "manager"})
    with logged_in_client(app, member) as c:
        c.put(f"{_base(code)}/outline", json={"titles": ["现状"]})
        assert c.put(f"{_base(code)}/sections/1", json={"body": f"日志应集中分析 [{doc_id}]。"}).status_code == 201
    if signed:
        with SessionLocal() as db:
            p = db.scalar(select(Project).where(Project.code == code))
            deliverables.get_deliverable(db, p, "D4").status = "signed"
            db.commit()
    return code, member


def _updates(code: str) -> list[dict]:
    with SessionLocal() as db:
        return kb_impact.project_updates(db, db.scalar(select(Project).where(Project.code == code)))


def _section(code: str) -> tuple[int, str]:
    with SessionLocal() as db:
        s = deliverables.get_deliverable(db, db.scalar(select(Project).where(Project.code == code)), "D4").sections[0]
        v = next(x for x in s.versions if x.version == s.current_version)
        return s.current_version, v.body


def _supersede(people, label: str, *, signed: bool = False) -> tuple[str, str, str, tuple]:
    """建新旧两条、项目章节先引用旧条，再写“取代”关系（知识管理员动作），返回（新、旧、项目、成员）。"""
    new = _publish(people, f"FRS-{label}-NEW-{TAG}")
    old = _publish(people, f"FRS-{label}-OLD-{TAG}")
    code, member = _project_citing(old, signed=signed)
    with SessionLocal() as db:
        controls.relate_items(db, new, "取代", old, actor=people["admin"].username)
    return new, old, code, member


# ---- 结构与口径 ----

def test_cases_and_samples_one_to_one():
    ids = [c["id"] for c in CASES]
    assert ids == [f"FRS-{i:02d}" for i in range(1, len(ids) + 1)]
    assert sorted(c["sample"] for c in CASES) == sorted(SS)
    assert {c["check"] for c in CASES} == CHECKS
    for c in CASES:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["check"] == SS[c["sample"]]["check"], c["id"]


def test_each_trigger_has_counter_example():
    """每种触发都有反例：依据仍现行不降级、无异常不进人工卡、未到期不动、再换版不重复标、错关系不触发、已签不改写、未签不登记。"""
    neg = {c["id"] for c in CASES if c["note"].startswith("反例")}
    assert neg == {"FRS-03", "FRS-08", "FRS-10", "FRS-12", "FRS-15", "FRS-17"}
    clean = next(c for c in CASES if c["id"] == "FRS-04")
    assert clean["expect"]["route"] == "none"                                 # 无异常不进人工卡


def test_text_virtual_no_qualification_no_banned():
    files = [*sorted(DIR.iterdir()), EVAL]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert quality.qualification_hits(text) == 0, f.name
        assert not any(c in text for c in ("测评结论", "认证结论", "通过测评")), f.name
    assert not _hits(files, _banned())


# ---- 触发：依据修订 / 废止 ----

@pytest.mark.parametrize("case,spec", _cases("basis_change"), ids=lambda x: x.get("id", "") if isinstance(x, dict) else "")
def test_basis_change(case, spec, people):
    doc = f"FRS示范标准{secrets.token_hex(3)}"
    basis = _publish_basis(people, f"{doc} 全文", document=doc)
    citing = _publish_basis(people, f"做法{secrets.token_hex(3)}", layer="L2", doc_type="MTD",
                            body=f"## 做法\n\n按《{doc}》执行。")
    ch = {"doc_id": basis, "status": spec["status"], "replaced_by": f"{doc}-新版" if spec["replaced_by"] else ""}
    with SessionLocal() as db:
        r = bd.downgrade(db, [ch], date.today(), recompute=False)
    exp = case["expect"]
    assert (citing in r.marked) is exp["marked"]
    assert _stale(citing) is exp["stale"]
    if exp["marked"]:
        assert _cur(citing).recheck_reason.startswith(exp["reason"])


# ---- 触发：有效期到期 ----

def _expiring(doc_type: str, due: bool) -> tuple[str, int]:
    layer = {"REF": "L4", "PIT": "L3"}.get(doc_type, "L3")
    review = date.today() - timedelta(days=1) if due else date.today() + timedelta(days=10)
    with SessionLocal() as db:
        item = KbItem(doc_id=f"KB-FRS{secrets.token_hex(4)}", layer=layer, domain="OPS", product="SOC",
                      doc_type=doc_type, stage="通用")
        db.add(item)
        db.flush()
        v = KbVersion(item_id=item.id, version=1, status="published", title="示范条目", body="## 做法\n\n示范正文。",
                      source_type="expert", review_date=review, published_at=datetime.now(UTC) - timedelta(days=800),
                      created_by="someone")
        db.add(v)
        db.flush()
        item.current_version_id = v.id
        db.commit()
        return item.doc_id, v.id


def _route(vid: int) -> str:
    with SessionLocal() as db:
        exc = {r["version_id"]: r for r in ingest_run.exceptions(db) if r.get("version_id")}
        expert = db.scalar(select(User).where(User.username == create_user((KNOWLEDGE_EXPERT,))[0]))
        cards = {t.ref_id for t in mt.collect_items(db, expert) if t.kind == "recheck"}
    assert not (vid in exc and vid in cards)                                  # 不两头派
    return "admin_exceptions" if vid in exc else "expert_card" if vid in cards else "none"


@pytest.mark.parametrize("case,spec", _cases("expiry"), ids=lambda x: x.get("id", "") if isinstance(x, dict) else "")
def test_expiry(case, spec):
    doc_id, vid = _expiring(spec["doc_type"], spec["due"])
    for _ in range(spec["feedback"]):
        _feedback(doc_id, "outdated")
    with SessionLocal() as db:
        out = auto_renew.run(db, db.get(KbVersion, vid))                     # 未接模型：有信号保守转复核
    exp = case["expect"]
    assert out == exp["outcome"]
    assert _route(vid) == exp["route"]
    if "by" in exp:
        assert _cur(doc_id).recheck_state == "" and _cur(doc_id).review_date > date.today()
    if exp["route"] == "admin_exceptions":
        with SessionLocal() as db:
            row = next(r for r in ingest_run.exceptions(db) if r.get("version_id") == vid)
        assert row["label"] == exp["label"]


# ---- 触发：视角映射换版 ----

def test_framework_supersede(people):
    [(first, _), (again, _)] = _cases("framework")
    ctl = f"FZ{TAG}.ORG.01"
    fw = f"FZFW{TAG}"
    catalog = {"version": "t0", "controls": [{"id": ctl, "name": "职责", "product": "SOC", "domain": "组织与人员",
                                               "industries": ["通用"]}]}
    maps = {"catalog_version": "t0", "frameworks": {fw: {"name": "示范依据", "version": "2019"}},
            "mappings": {ctl: [{"fw": fw, "clause": "A.1", "rel": "交集", "strength": 7, "why": "职责"}]}}
    doc = _publish(people, f"FRS-FW-{TAG}", [f"{ctl}.a"])
    code, _ = _project_citing(doc)
    with SessionLocal() as db:
        controls.import_catalog(db, catalog, maps)
        db.commit()
        r1 = controls.supersede_framework(db, fw, "2019", new_version="2025", new_name="示范依据 2025")
        db.commit()
        r2 = controls.supersede_framework(db, fw, "2025", new_version="2026", new_name="示范依据 2026")
        db.commit()
    assert (doc in r1["marked"]) is first["expect"]["marked"]
    assert (doc in r2["marked"]) is again["expect"]["marked"]
    [row] = _updates(code)
    assert row["change"] == kb_impact.BASIS and first["expect"]["change"] == "basis"


# ---- 触发：条目关系变更 ----

@pytest.mark.parametrize("case,spec", _cases("relation"), ids=lambda x: x.get("id", "") if isinstance(x, dict) else "")
def test_relation(case, spec, people):
    new = _publish(people, f"FRS-REL-NEW-{secrets.token_hex(3)}")
    old = _publish(people, f"FRS-REL-OLD-{secrets.token_hex(3)}")
    code, _ = _project_citing(old)
    with logged_in_client(app, create_user(("knowledge_admin",))) as a:
        r = a.post(f"/api/kb/panorama/items/{new}/relations", json={"relation": spec["relation"], "to": old})
    exp = case["expect"]
    assert r.status_code == exp["status"]
    rows = _updates(code)
    if exp["change"] is None:
        assert rows == [] and not _stale(old)
    else:
        [row] = rows
        assert row["change"] == kb_impact.BASIS and (row["old"], row["new"]) == (old, new)
        assert _stale(old) is exp["stale"]


# ---- 项目侧：在途“依据已换版 · 看勘误”两种选择 ----

@pytest.mark.parametrize("case,spec", _cases("section_choice"), ids=lambda x: x.get("id", "") if isinstance(x, dict) else "")
def test_section_choice(case, spec, people):
    new, old, code, member = _supersede(people, spec["choice"].upper())
    exp = case["expect"]
    [row] = _updates(code)
    assert row["change"] == kb_impact.BASIS == exp["before"]
    ver, body = _section(code)
    if spec["choice"] == "rewrite":                                          # 按新版重写本段：改引新条目
        payload = {"body": f"日志应集中分析 [{new}]。", "base_version": ver}
    else:                                                                    # 保留并注明：段末加注、存新版本
        payload = {"body": f"{body}\n\n（注：所引依据已换版，本段保留原表述。）", "note": exp["note"], "base_version": ver}
    with logged_in_client(app, member) as c:
        assert c.put(f"{_base(code)}/sections/1", json=payload).status_code == 201
    assert len(_updates(code)) == exp["after"]
    assert _section(code)[0] == ver + 1


# ---- 项目侧：已签不动，走勘误卡 ----

def test_signed_not_rewritten(people):
    [(case, _)] = _cases("signed")
    old_doc = _publish(people, f"FRS-SIGN-OLD-{TAG}")
    code, _ = _project_citing(old_doc, signed=True)
    before = _section(code)
    new_doc = _publish(people, f"FRS-SIGN-NEW-{TAG}")
    with SessionLocal() as db:
        controls.relate_items(db, new_doc, "取代", old_doc, actor="frs-admin")
        loops.scan_errata(db)
        p = db.scalar(select(Project).where(Project.code == code))
        cards = list(db.scalars(select(Confirmation).where(Confirmation.project_id == p.id,
                                                           Confirmation.kind == loops.ERRATA)))
    exp = case["expect"]
    assert len(cards) == exp["errata_card"] and exp["title"] in cards[0].title
    assert (_section(code) == before) is exp["section_unchanged"]             # 原签署版本不被自动改写


# ---- 项目侧：质量事件“引用已废止依据” ----

@pytest.mark.parametrize("case,spec", _cases("quality"), ids=lambda x: x.get("id", "") if isinstance(x, dict) else "")
def test_quality_incident(case, spec, people):
    _, old, code, _ = _supersede(people, f"QE{int(spec['signed'])}", signed=spec["signed"])
    with SessionLocal() as db:
        rows = list(db.scalars(select(QualityIncident).where(QualityIncident.project_code == code)))
        again = qi.register_signed_basis(db, old)                            # 程序已在“取代”时自动登记，不重复
        db.commit()
    exp = case["expect"]
    assert len(rows) == exp["incidents"] and again == []
    if rows:
        assert rows[0].category == exp["category"] and qi.CATEGORIES[exp["category"]] == "引用已废止依据"
        assert rows[0].ref_kind == "deliverable" and rows[0].description_len > 0     # 只记长度，不记原文


# ---- 指标：到期：自动续期 N · 待复核 N ----

def test_metric():
    [(case, spec)] = _cases("metric")
    with SessionLocal() as db:
        before = auto_renew.summary(db)
    for _ in range(spec["renew"]):
        _, vid = _expiring("MTD", True)
        with SessionLocal() as db:
            assert auto_renew.run(db, db.get(KbVersion, vid)) == "renewed"
    for _ in range(spec["flag"]):
        doc_id, vid = _expiring("MTD", True)
        _feedback(doc_id, "outdated")
        with SessionLocal() as db:
            assert auto_renew.run(db, db.get(KbVersion, vid)) == "flagged"
    with SessionLocal() as db:
        after = auto_renew.summary(db)
    exp = case["expect"]
    renewed, flagged = after["renewed"] - before["renewed"], after["flagged"] - before["flagged"]
    assert (renewed, flagged) == (exp["renewed"], exp["flagged"])
    assert f"到期：自动续期 {renewed} · 待复核 {flagged}" == exp["label"]
    text = json.dumps(after, ensure_ascii=False)
    assert "示范正文" not in text                                             # 指标只出数字
