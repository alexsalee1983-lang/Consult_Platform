"""#857 知识补齐③：槽位认可、12 统一域复核推成专家任务卡（docs/知识中心开发计划v3.3.md 第六节）。

用临时目录里的最小产品配置和统一域文件（虚拟内容），不碰仓库配置；审计只记编号、指纹、结论与配置值，说明只记长度。
"""
import json
import shutil
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import expert_signoff as es
from app.main import app
from app.models import AuditLog, User
from app.products.config import catalog_dir
from app.services import rule_set

from .conftest import create_user, logged_in_client


@pytest.fixture()
def base(tmp_path: Path) -> Path:
    """仓库配置原样拷一份（产品、模块、Agent 引用都齐），改统一域文件版本号，避免与其他测试的审计指纹相撞。"""
    src = catalog_dir()
    for d in ("products", "modules", "industries"):
        if (src / d).is_dir():
            shutil.copytree(src / d, tmp_path / d)
    (tmp_path / "knowledge" / "controls").mkdir(parents=True)
    tag = uuid.uuid4().hex[:8]
    (tmp_path / es.DOMAINS_FILE).write_text(
        f"version: t-{tag}\nstatus: draft\nexpert_review: pending\n"
        "domains:\n- {key: GOV, name: 治理与战略}\n- {key: NET, name: 网络与边界}\n", encoding="utf-8")
    return tmp_path


def _user(name: str) -> User:
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        db.expunge(u)
        return u


def _owners(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setattr(get_settings(), "kb_signoff_owners", value)


def test_owners_parse(monkeypatch):
    _owners(monkeypatch, " soc:zj1 , IRE:zj2,bad,:x")
    assert es.owners() == {"SOC": "zj1", "IRE": "zj2"}


def test_pending_slots_grouped_by_product_deliverable(base):
    with SessionLocal() as db:
        cards = es.pending_slots(db, base)
    soc = {dl: len(v) for (p, dl), v in cards.items() if p == "SOC"}
    assert soc and all(dl.startswith("D") for dl in soc)
    assert ("IRE", "D3") in cards
    assert all(s["expert_review"] != "done" and s["sig"] for v in cards.values() for s in v)


def test_cards_routed_to_owner_and_sign(base, monkeypatch):
    soc_owner, other = create_user(roles=("knowledge_expert",)), create_user(roles=("knowledge_expert",))
    _owners(monkeypatch, f"SOC:{soc_owner[0]}")
    experts = sorted({soc_owner[0], other[0]})
    with SessionLocal() as db:
        cards = es.tasks(db, experts, base)
    soc = [c for c in cards if c["kind"] == es.SLOT_KIND and c["title"].startswith("SOC D4")]
    assert len(soc) == 1 and soc[0]["assignee"] == soc_owner[0]
    assert soc[0]["count"] >= 2 and soc[0]["link"] == f"{es.LINK}?card={soc[0]['ref_id']}"
    assert es.LINK == "/kb/card/signoff"                                  # #1234 K2：卡内处理，不再落旧页
    ire = [c for c in cards if c["kind"] == es.SLOT_KIND and c["title"].startswith("IRE")]
    assert ire and all(c["assignee"] in experts for c in ire)          # IRE 没配人：在知识专家里轮转

    ref = soc[0]["ref_id"]
    with SessionLocal() as db:
        slots = es._find_card(db, ref, base)[2]
    first, second = slots[0], slots[1]
    me = _user(soc_owner[0])
    with SessionLocal() as db:
        with pytest.raises(es.SignoffError, match="没有改动"):
            es.sign_slots(db, me, ref, [{"id": first["id"], "decision": "modify", "need": first["need"]}], base)
        with pytest.raises(es.SignoffError, match="结论"):
            es.sign_slots(db, me, ref, [{"id": first["id"], "decision": "maybe"}], base)
        with pytest.raises(es.SignoffError, match="没有待认可"):
            es.sign_slots(db, me, ref, [{"id": "nope", "decision": "accept"}], base)
        out = es.sign_slots(db, me, ref, [{"id": first["id"], "decision": "accept", "note": "按公开方法可用"},
                                          {"id": second["id"], "decision": "modify", "need": 3, "required": True}], base)
    assert out["signed"] == 2 and out["left"] == len(slots) - 2
    with SessionLocal() as db:
        left = es.pending_slots(db, base).get(("SOC", "D4"), [])
        row = db.scalars(select(AuditLog).where(AuditLog.action == es.SLOT_ACTION)
                         .order_by(AuditLog.id.desc()).limit(1)).one()
    assert {s["id"] for s in left} == {s["id"] for s in slots[2:]}
    d = json.loads(row.detail)
    assert d["items"][0]["note_len"] == len("按公开方法可用") and "按公开方法可用" not in row.detail   # 说明只记长度
    assert d["items"][1] == {"id": second["id"], "sig": second["sig"], "decision": "modify", "note_len": 0,
                                  "need": 3, "required": True}
    with SessionLocal() as db:
        exp = es.export(db)
    assert any(x["id"] == second["id"] and x["need"] == 3 for x in exp["slots"]["SOC"])


def test_domain_review_two_reviewers(base, monkeypatch):
    a, b = create_user(roles=("knowledge_expert",)), create_user(roles=("knowledge_expert",))
    _owners(monkeypatch, f"SOC:{a[0]},IRE:{b[0]}")
    experts = sorted({a[0], b[0]})
    with SessionLocal() as db:
        assert es.domain_reviewers(db, experts, base) == experts
        cards = [c for c in es.tasks(db, experts, base) if c["kind"] == es.DOMAIN_KIND]
    assert sorted(c["assignee"] for c in cards) == experts and cards[0]["count"] == 2

    ua = _user(a[0])
    with SessionLocal() as db:
        with pytest.raises(es.SignoffError, match="没给结论"):
            es.review_domains(db, ua, [{"key": "GOV", "decision": "accept"}], base)
        with pytest.raises(es.SignoffError, match="新名称"):
            es.review_domains(db, ua, [{"key": "GOV", "decision": "rename", "name": "治理与战略"},
                                       {"key": "NET", "decision": "accept"}], base)
        es.review_domains(db, ua, [{"key": "GOV", "decision": "accept"},
                                   {"key": "NET", "decision": "rename", "name": "网络与通信"}], base)
        with pytest.raises(es.SignoffError) as e:
            es.review_domains(db, ua, [{"key": "GOV", "decision": "accept"}, {"key": "NET", "decision": "accept"}], base)
        assert e.value.status == 409
        assert es.domain_reviewers(db, experts, base) == [b[0]]          # 另一位仍要复核

    (base / es.DOMAINS_FILE).write_text((base / es.DOMAINS_FILE).read_text(encoding="utf-8")
                                        .replace("expert_review: pending", "expert_review: done"), encoding="utf-8")
    with SessionLocal() as db:
        assert es.domain_reviewers(db, experts, base) == []
        assert not [c for c in es.tasks(db, experts, base) if c["kind"] == es.DOMAIN_KIND]


def test_my_tasks_and_api(monkeypatch):
    ex = create_user(roles=("knowledge_expert",))
    _owners(monkeypatch, f"SOC:{ex[0]},IRE:{ex[0]}")
    with logged_in_client(app, ex) as c:
        body = c.get("/api/my-tasks").json()
        kinds = {t["kind"] for t in body["tasks"]} | {k for k, v in body["kinds"].items() if v["count"]}
        listing = c.get("/api/kb/signoff").json()
        assert listing["cards"] and listing["domains"]["pending"] is True
        card = listing["cards"][0]
        r = c.post(f"/api/kb/signoff/cards/{card['ref_id']}", json={"items": [{"id": "nope", "decision": "accept"}]})
        assert r.status_code == 422
    assert body["kinds"]["slot_signoff"]["name"] == "槽位认可"
    assert "slot_signoff" in kinds or body["queued"] > 0                 # 超过每周工时的排队
    admin = create_user(roles=("knowledge_admin",))
    with logged_in_client(app, admin) as c:
        assert c.get("/api/kb/signoff").status_code == 200
        assert c.post("/api/kb/signoff/domains", json={"items": []}).status_code == 403


def test_cli_export(tmp_path):
    from app import cli

    out = tmp_path / "signoff.json"
    assert cli.main(["kb-signoff-export", "--out", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert set(data) == {"slots", "domains"}


def test_b76_domain_review_reason_required_and_stored_as_hash(base, monkeypatch):
    """B76：改名、驳回须写理由；理由不落原文，只记长度与摘要哈希。"""
    a = create_user(roles=("knowledge_expert",))
    _owners(monkeypatch, f"SOC:{a[0]}")
    ua = _user(a[0])
    with SessionLocal() as db:
        with pytest.raises(es.SignoffError, match="理由"):
            es.review_domains(db, ua, [{"key": "GOV", "decision": "accept"},
                                       {"key": "NET", "decision": "reject"}], base, experts=[a[0]])
        es.review_domains(db, ua, [{"key": "GOV", "decision": "accept"},
                                   {"key": "NET", "decision": "reject", "note": "与边界防护重叠，建议并入"}],
                          base, experts=[a[0]])
        row = db.scalars(select(AuditLog).where(AuditLog.action == es.DOMAIN_ACTION, AuditLog.actor == a[0])).one()
    assert "并入" not in row.detail
    net = [x for x in json.loads(row.detail)["items"] if x["key"] == "NET"][0]
    assert net["decision"] == "reject" and net["note_len"] == 12 and len(net["note_sha"]) == 16


def test_b76_all_reviews_closed_bumps_ontology_version(base, monkeypatch):
    """B76：全部复核人提交后自动升本体版本（+1，记变更摘要，进审计），只升一次。"""
    a, b = create_user(roles=("knowledge_expert",)), create_user(roles=("knowledge_expert",))
    _owners(monkeypatch, f"SOC:{a[0]},IRE:{b[0]}")
    experts = sorted({a[0], b[0]})
    with SessionLocal() as db:
        before = es.ontology_version(db, base)
        r1 = es.review_domains(db, _user(a[0]), [{"key": "GOV", "decision": "accept"},
                                                 {"key": "NET", "decision": "rename", "name": "网络与通信", "note": "对齐 22239"}],
                               base, experts=experts)
        assert "ontology_version" not in r1 and es.ontology_version(db, base) == before   # 还有人没复核，不升
        r2 = es.review_domains(db, _user(b[0]), [{"key": "GOV", "decision": "accept"}, {"key": "NET", "decision": "accept"}],
                               base, experts=experts)
        # #1238：复核关闭只出业务负责人审批卡，批准前不升版；平台发起，任何负责人都可批
        assert "ontology_version" not in r2 and es.ontology_version(db, base) == before
        card = r2["ontology_approval"]
        assert card in [c["id"] for c in rule_set.pending_cards(db) if c["kind"] == "ontology"]
        rule_set.decide(db, "lead_x", card, True)
        assert es.ontology_version(db, base) == es.bump_version(before) != before
        rows = db.scalars(select(AuditLog).where(AuditLog.action == es.ONTOLOGY_ACTION)).all()
        mine = [json.loads(r.detail) for r in rows if json.loads(r.detail).get("sig") == r1["sig"]]
    assert len(mine) == 1
    d = mine[0]
    assert d["from"] == before and d["version"] == es.bump_version(before) and sorted(d["reviewers"]) == experts
    assert d["counts"] == {"accept": 3, "rename": 1, "reject": 0}
    assert d["renamed"] == [{"key": "NET", "name": "网络与通信"}] and "采纳 3" in d["summary"]


def test_1238_ontology_bump_rejected_keeps_version(base, monkeypatch):
    """#1238：业务负责人驳回本体升版卡，版本不动；同一指纹不重复出卡。"""
    a = create_user(roles=("knowledge_expert",))
    _owners(monkeypatch, f"SOC:{a[0]}")
    with SessionLocal() as db:
        before = es.ontology_version(db, base)
        items = [{"key": "GOV", "decision": "accept"}, {"key": "NET", "decision": "reject", "note": "并入其他域"}]
        r = es.review_domains(db, _user(a[0]), items, base, experts=[a[0]])
        card = r["ontology_approval"]
        assert es._close_review(db, r["sig"], base) == card                 # 已有待审批卡，返回同一张
        rule_set.decide(db, "lead_y", card, False)
        assert es.ontology_version(db, base) == before
        assert card not in [c["id"] for c in rule_set.pending_cards(db)]


def test_b76_bump_version():
    assert es.bump_version("v1") == "v2"
    assert es.bump_version("v1.9") == "v1.10"
    assert es.bump_version("draft") == "draft.2"
    assert es.bump_version("") == "v1"


def test_2390_domain_add_bumps_major_and_recomputes_snapshot(base, monkeypatch):
    """#2390（总成 6.9 第 6 条“新控制域”）：统一域增删后复核关闭升本体大版本，审计记增删；批准即重算当天知识健康快照。"""
    from app.kb import health_snapshot
    from app.models.kb import KbHealthSnapshot

    a = create_user(roles=("knowledge_expert",))
    _owners(monkeypatch, f"SOC:{a[0]}")
    ok = [{"key": "GOV", "decision": "accept"}, {"key": "NET", "decision": "accept"}]
    with SessionLocal() as db:
        card = es.review_domains(db, _user(a[0]), ok, base, experts=[a[0]])["ontology_approval"]
        rule_set.decide(db, "lead_m1", card, True)
        v1 = es.ontology_version(db, base)
        assert es._last_bump(db)["keys"] == ["GOV", "NET"] and es._last_bump(db)["added"] == []
        path = base / es.DOMAINS_FILE
        path.write_text(path.read_text(encoding="utf-8") + "- {key: SUP, name: 供应链与外包}\n", encoding="utf-8")
        card = es.review_domains(db, _user(a[0]), [*ok, {"key": "SUP", "decision": "accept"}], base,
                                 experts=[a[0]])["ontology_approval"]
        rule_set.decide(db, "lead_m2", card, True)
        d = es._last_bump(db)
        assert es.ontology_version(db, base) == es.bump_major(v1) == d["version"]
        assert d["added"] == ["SUP"] and d["removed"] == [] and "升大版本" in d["summary"]
        snap = db.scalar(select(KbHealthSnapshot).where(KbHealthSnapshot.snap_date == health_snapshot.utcnow().date()))
        assert snap is not None and snap.ontology_version == d["version"]


def test_2390_bump_major():
    assert es.bump_major("v1") == "v2"
    assert es.bump_major("v1.9") == "v2"
    assert es.bump_major("t-ab12.3") == "t-ab13"
    assert es.bump_major("draft") == "draft.2"
