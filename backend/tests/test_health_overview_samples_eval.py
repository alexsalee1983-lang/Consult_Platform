"""六期 #2228：健康总览四态 / 原因四类 / 产品 × 行业 × 地域格 / 快照规则版本 / 月度计划补齐卡去重的虚拟样例与评测题校验（总成 v3.5 6.2）。

校验：yaml 结构、样例与题一一对应、只含虚拟客户、资质用语为 0、无禁用旧词；
并用现有函数核 expect：reconcile.judge_slot / chapter_status / _page_reason / REASONS、health_snapshot.take、month_plan.build + my_tasks.collect。
（test_health_overview_eval.py 是 Agent 评测题 health-overview.yaml 的覆盖测试，与本文件无关。）
"""
from __future__ import annotations

import json
import re
import secrets
from datetime import date
from pathlib import Path

from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.core.yamlx import yaml_load
from app.kb import health_snapshot as hs
from app.kb import meta
from app.kb import month_plan as mp
from app.kb import reconcile as rc
from app.models import AuditLog, User
from app.models.kb import KbHealthSnapshot
from app.project import my_tasks, quality
from tests.test_kb_month_plan import CAP, _close, _gaps, _rec, _v33
from tests.test_pack_terms import _banned, _hits

from .conftest import create_user

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "knowledge/samples/_health"
EVAL = ROOT / "knowledge/eval/health_overview.yaml"
CUSTOMERS = {"BANK-A", "GRID-B", "MFG-C"}
HEAD_KEYS = {"sample", "client", "product", "check", "spec", "why"}
CHECKS = {"state", "reason_map", "grid", "snapshot", "plan_cards"}
CODE_RE = re.compile(r"\b[A-Z]{2,6}-[A-Z]\b")
SNAP_DAY = date(2031, 9, 1)         # 远离“今天”，免得与 worker、其他用例的快照撞日期


def _samples() -> dict[str, dict]:
    out = {}
    for p in sorted(DIR.glob("hov-*.md")):
        _, head, body = p.read_text(encoding="utf-8").split("---\n", 2)
        h = yaml_load(head)
        assert set(h) == HEAD_KEYS and h["sample"] == p.stem, p.name
        assert "虚拟" in body and h["check"] in CHECKS and h["client"] in CUSTOMERS, p.name
        out[p.stem] = h
    return out


def _cases(check: str | None = None) -> list[dict]:
    cs = yaml_load(EVAL.read_text(encoding="utf-8"))
    return [c for c in cs if check is None or c["check"] == check]


def _spec(c: dict) -> dict:
    return _samples()[c["sample"]]["spec"]


def _judge(spec: dict, industry: str = "银行", jur: str = "CN") -> list[dict]:
    """按样例 spec 造一个槽位与供给，返回槽位判定列表（no_slots 时为空）。"""
    if spec.get("no_slots"):
        return []
    layer = spec["layer"]
    typ = meta.KNOWLEDGE_LAYERS[layer][0]
    slot = {"id": "ho-slot", "checkpoint": "X.A.01.a", "layer": layer, "type": typ, "required": spec["required"]}
    supply = [rc.Supply(i, ("X.A.01",), typ, grade=s["grade"], state=s["state"], industries=tuple(spec.get("industries", ())),
                        jurisdiction=spec.get("jurisdiction", "")) for i, s in enumerate(spec["supply"], 1)]
    return [rc.judge_slot(slot, supply, industry, jur, lambda *_: [], {}, rc.load_rules())]


def test_structure_and_virtual_only() -> None:
    ss, cs = _samples(), _cases()
    assert len(ss) >= 8 and len(cs) >= 8
    assert {h["check"] for h in ss.values()} == CHECKS and {h["client"] for h in ss.values()} == CUSTOMERS
    assert len({c["id"] for c in cs}) == len(cs) and {c["sample"] for c in cs} == set(ss)
    for c in cs:
        assert set(c) == {"id", "check", "sample", "expect", "note"} and c["note"], c["id"]
        assert c["check"] == ss[c["sample"]]["check"], c["id"]
    for f in [*DIR.iterdir(), EVAL]:
        text = f.read_text(encoding="utf-8")
        assert set(CODE_RE.findall(text)) <= CUSTOMERS, f.name
        assert quality.qualification_hits(text) == 0, f.name
    assert not _hits([*DIR.iterdir(), EVAL], _banned())


def test_four_states_and_four_reasons() -> None:
    cs = _cases("state") + _cases("reason_map")
    assert {c["expect"].get("label") for c in cs} >= {"可写", "勉强", "不能写", "未定义"}
    assert {x for c in cs for x in c["expect"].get("reasons", [])} | {"notfound"} == set(rc.REASONS)
    for c in _cases("state"):
        slots = _judge(_spec(c))
        ch, x = rc.chapter_status(slots), c["expect"]
        assert ch == x["chapter"] and rc.LABEL[ch] == x["label"], c["id"]
        got = sorted({r for s in slots for r in s["reasons"]})
        assert got == x["reasons"], c["id"]
        assert (rc._page_reason(slots[0]) if slots and slots[0]["state"] != "ok" else "") == x["page"], c["id"]
    assert rc.PAGE_STATE["grey"] == "undefined"


def test_reason_map() -> None:
    for c in _cases("reason_map"):
        spec = _spec(c)
        assert rc._page_reason(spec) == c["expect"]["page"], c["id"]
        assert rc.REASONS[spec["reasons"][0]] == c["expect"]["text"], c["id"]


def test_grid_product_industry_region() -> None:
    for c in _cases("grid"):
        got = {f"{i}-{j}": rc.chapter_status(_judge(_spec(c), i, j)) for i, j in (("银行", "CN"), ("银行", "HK"), ("电力", "CN"))}
        assert got == c["expect"], c["id"]


def test_snapshot_records_rules_version() -> None:
    for c in _cases("snapshot"):
        v33 = {"rules_version": c["expect"]["rules_version"], "recent_days": 90, "products": {}, "heat": {}, "slots": {}}
        try:
            with SessionLocal() as db:
                snap, new = hs.take(db, SNAP_DAY, v33=v33, ontology="v-ho")
                assert new and snap.rules_version == c["expect"]["rules_version"], c["id"]
                again, new2 = hs.take(db, SNAP_DAY, v33={**v33, "rules_version": "other"}, ontology="v-ho")
                assert not new2 and again.rules_version == c["expect"]["rules_version"], c["id"]   # 当天已有不覆盖
        finally:
            with SessionLocal() as db:
                db.execute(delete(KbHealthSnapshot).where(KbHealthSnapshot.snap_date == SNAP_DAY))
                db.commit()


def test_plan_human_gap_one_card(monkeypatch) -> None:
    from app.kb import gap_plan

    for c in _cases("plan_cards"):
        spec, tag, day = _spec(c), secrets.token_hex(3), date(2031, 6, 1)
        vet = create_user(("consultant",))
        monkeypatch.setattr(gap_plan, "_veterans", lambda db, products, prod=None: [vet[0]])
        with SessionLocal() as db:
            g = _gaps(db, tag, [("ext", 0, None)])["ext"]
            g.route = spec["route"]
            db.commit()
            gid = g.id
            for _ in range(spec["builds"]):
                mp.build(db, day, reason="monthly", rec=_rec(tag, [("ext", True, 5.0, "实践")]), v33=_v33(), **CAP)
            u = db.scalar(select(User).where(User.username == vet[0]))
            cards = [t for t in my_tasks.collect(db, u) if t.kind == "kb_gap" and t.ref_id == gid]
            audits = [r for r in db.scalars(select(AuditLog).where(AuditLog.action == "kb.month_plan.assign"))
                      if json.loads(r.detail).get("gap") == gid]
            assert (len(cards), len(audits)) == (c["expect"]["cards"], c["expect"]["audits"]), c["id"]
            _close(db, gid, "dropped")            # 不删缺口行：审计只增不改，编号被复用会让别的用例按编号数到本例的审计
            db.execute(delete(KbHealthSnapshot).where(KbHealthSnapshot.snap_date >= date(2031, 5, 1),
                                                      KbHealthSnapshot.snap_date <= date(2031, 7, 31)))
            db.commit()
