"""六期 issue 2351：交付链无死路不变式（后端管配置与状态机；前端 vitest 管页面动作，见 frontend/src/chainNoDeadend.test.js）。

5 个产品的全部交付件：每个工序可达、每个交付件有产出路径与签署出口、确认卡都有处理出口；故意造的死路配置被拦下。
虚拟客户，模型打桩。
"""
import json
from dataclasses import replace
from pathlib import Path

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Confirmation, Project
from app.products import chain_check, config
from app.project import (card_model, comments, confirmations, consistency, customizations, freeze, gap_judgement,
                         multifile, tradeoffs)

from .test_a26_deliv import _draft, _review, _url, model, team  # noqa: F401  model、team 是 fixture

PRODUCTS = ("DSM", "IRE", "ISO", "NSG", "SOC")
FIXTURE = Path(__file__).resolve().parents[2] / "frontend" / "src" / "chainProducts.json"


def _cat() -> config.Catalog:
    return config.load()


def _snapshot() -> dict:
    """前端 vitest 用的产物：产品 → 交付件（编号、改法、审阅级、产出路径）。"""
    cat = _cat()
    return {code: [{"code": d.code, "edit": d.edit, "review_profile": d.review_profile,
                    "producer": chain_check.producer_of(cat.products[code], d.code)}
                   for d in cat.products[code].deliverables] for code in PRODUCTS}


def test_five_products_all_ready():
    cat = _cat()
    assert set(PRODUCTS) <= set(cat.products)
    assert all(cat.products[c].status == "ready" and cat.products[c].deliverables for c in PRODUCTS)


def test_every_product_chain_has_no_dead_end():
    cat = _cat()
    problems = [x for c in PRODUCTS for x in chain_check.chain_dead_ends(cat.products[c], freeze.UPSTREAM)]
    assert problems == []
    for c in PRODUCTS:   # 每个交付件都有产出路径（全覆盖：D1～D8）
        p = cat.products[c]
        assert all(chain_check.producer_of(p, d.code) for d in p.deliverables), c


def test_frontend_fixture_in_sync():
    """frontend/src/chainProducts.json 与产品配置一致；不一致时照本测试 _snapshot() 重新生成。"""
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == _snapshot()


# ---- 故意造的死路配置被拦下 ----

def _soc() -> config.Product:
    return _cat().products["SOC"]


def test_dead_step_input_caught():
    p = _soc()
    bad = replace(p.chain[1], inputs=("run:nosuch",))
    out = chain_check.chain_dead_ends(replace(p, chain=(p.chain[0], bad, *p.chain[2:])), freeze.UPSTREAM)
    assert any("run:nosuch" in x and "走不到" in x for x in out)


def test_step_input_from_later_step_caught():
    p = _soc()
    first = replace(p.chain[0], inputs=("D8",))      # 第一步就要最后一步的产出
    out = chain_check.chain_dead_ends(replace(p, chain=(first, *p.chain[1:])), freeze.UPSTREAM)
    assert any("D8" in x and "后面的步骤" in x for x in out)


def test_deliverable_without_producer_caught():
    p = _soc()
    chain = tuple(s for s in p.chain if s.output != "D6")
    out = chain_check.chain_dead_ends(replace(p, chain=chain), freeze.UPSTREAM)
    assert any("D6 没有产出路径" in x for x in out)


def test_missing_form_caught(tmp_path):
    out = chain_check.chain_dead_ends(_soc(), freeze.UPSTREAM, forms_dir=tmp_path)
    assert any("D1 没有产出路径" in x for x in out)


def test_missing_outputs_and_bad_profile_caught():
    p = _soc()
    raw = {**p.raw, "outputs": {k: v for k, v in p.raw["outputs"].items() if k != "D7"}}
    dl = tuple(replace(d, review_profile="nosign") if d.code == "D5" else d for d in p.deliverables)
    out = chain_check.chain_dead_ends(replace(p, raw=raw, deliverables=dl), freeze.UPSTREAM)
    assert any("D7 在 outputs 里没有组成件" in x for x in out)
    assert any("D5 审阅级" in x for x in out)


def test_upstream_cycle_and_foreign_upstream_caught():
    out = chain_check.chain_dead_ends(_soc(), {**freeze.UPSTREAM, "D4": ("D3", "D8")})
    assert any("成环" in x for x in out)
    out = chain_check.chain_dead_ends(_soc(), {**freeze.UPSTREAM, "D5": ("D4", "D9")})
    assert any("D9 不在本产品" in x for x in out)


# ---- 确认卡都有处理出口 ----

def _all_kinds() -> set[str]:
    return (set(confirmations.KINDS) | {confirmations.FEEDBACK_KIND} | set(card_model.GATE_KINDS)
            | set(card_model.TYPE_OF) | {comments.SUGGEST_KIND, comments.PROCESS_KIND, comments.OFFLINE_KIND,
                                         customizations.CARD_KIND, customizations.PM_KIND, consistency.KIND,
                                         gap_judgement.EVIDENCE_KIND, tradeoffs.KIND, *multifile.CARD_KINDS})


def test_every_card_kind_has_resolver():
    assert chain_check.card_dead_ends(_all_kinds(), card_model.owner_of) == []


def test_client_only_card_kind_caught():
    owner = {**card_model.OWNER_OF, "只等客户": "client"}
    out = chain_check.card_dead_ends([*_all_kinds(), "只等客户"], lambda k: owner.get(k, "consultant"))
    assert out == ["确认卡 只等客户 归 client 处理，平台上没人能点处理"]


def test_every_gate_card_kind_resolves_and_unblocks(team, model):  # noqa: F811
    """拦签署的每类卡：项目经理写意见即可处理，处理后不再拦提交签署（不会卡死在某类卡上）。"""
    code, _, member, mgr, _ = team
    _draft(member, code)
    _review(member, code)
    opts = [{"key": "A", "text": "按方案一写"}, {"key": "B", "text": "按方案二写"}]
    for kind in sorted(card_model.GATE_KINDS):
        with SessionLocal() as db:
            p = db.scalar(select(Project).where(Project.code == code))
            assert p is not None
            c = Confirmation(project_id=p.id, kind=kind, title=f"{kind}测试卡", agent="方案设计 Agent",
                             deliverable_code="D4", options=opts, status="open")
            db.add(c)
            db.commit()
            cid = c.id
        blocked = member.get(_url(code, "D4", "signoff")).json()
        assert blocked["gate"] is False, kind
        r = mgr.post(f"/api/confirmations/{cid}/resolve", json={"resolution": "已与客户核对，按现稿处理"})
        assert r.status_code == 200, (kind, r.text)
        state = member.get(_url(code, "D4", "signoff")).json()
        assert not any("影响正文" in x or "影响卡" in x for x in state["reasons"]), (kind, state["reasons"])
