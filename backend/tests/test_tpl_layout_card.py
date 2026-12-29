"""#1586 总成 6.10、附录 A12：知识专家“版式认可”卡——我的任务出卡、直达卡内差异视图；前一环（知识管理员审）已过才出；作者不能自审。"""
import pytest

from app.main import app
from app.services import storage

from .conftest import create_user, logged_in_client
from .test_doc_templates import _cand, _tpl, _tpl_margin, _upload, mem  # noqa: F401  mem 是夹具


@pytest.fixture()
def store(mem, monkeypatch):  # noqa: F811
    """PostgreSQL 共用库里别的用例留下的待去标识投料：我的任务会读其 parsed.json，桩里没有就当空。"""
    monkeypatch.setattr(storage, "get", lambda area, key: mem.get(key, b"{}"))
    return mem


def _c(roles):
    return logged_in_client(app, create_user(roles))


def _cards(c) -> list[dict]:
    return [t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "template_layout"]


def test_layout_card_for_expert_after_review(store):
    km, km2, lead = _c(("knowledge_admin",)), _c(("knowledge_admin",)), _c(("project_lead",))
    expert = _c(("knowledge_expert",))
    v1 = _upload(km, _tpl(cover="首版")).json()
    lead.post(f"/api/settings/templates/{v1['id']}/approve")
    v2 = _cand(km, _tpl_margin("改页边距"), "basis").json()
    assert v2["needs_expert"] and v2["stage"] == "candidate"
    assert _cards(expert) == []                                            # 知识管理员还没审，不出卡
    assert expert.post(f"/api/settings/templates/{v2['id']}/expert-ack").status_code == 409
    km2.post(f"/api/settings/templates/{v2['id']}/review", json={"approve": True})
    cards = _cards(expert)
    assert len(cards) == 1, cards
    card = cards[0]
    assert card["ref_id"] == v2["id"] and card["link"] == f"/kb/card/layout?ref={v2['id']}"
    assert card["action"] == "去认可" and v2["label"] in card["title"]
    assert "依据修订" not in str(card)                                       # 不带修订说明原文
    assert _cards(km) == [] and _cards(lead) == []                          # 只给知识专家
    assert expert.post(f"/api/settings/templates/{v2['id']}/expert-ack").status_code == 200
    assert _cards(expert) == []                                            # 认可后收卡
    assert [t["ref_id"] for t in lead.get("/api/my-tasks").json()["tasks"]
            if t["kind"] == "template_approval"] == [v2["id"]]              # 转给业务负责人批


# AC-kact-04
def test_layout_author_cannot_self_ack(store):
    """作者不能自审：上传人、审核人都不出卡，认可 403；另一位知识专家出卡。"""
    both, both2 = _c(("knowledge_admin", "knowledge_expert")), _c(("knowledge_admin", "knowledge_expert"))
    other = _c(("knowledge_expert",))
    v = _cand(both, _tpl_margin("自己传的"), "upload", sign=True).json()
    assert v["needs_expert"]
    both2.post(f"/api/settings/templates/{v['id']}/review", json={"approve": True})
    for c in (both, both2):
        assert _cards(c) == []
        assert c.post(f"/api/settings/templates/{v['id']}/expert-ack").status_code == 403
    assert [t["ref_id"] for t in _cards(other)] == [v["id"]]
