"""五期 A57：定制项可去掉整份交付件。

与“增删组件须项目经理确认”同一流程：对话提出 → 顾问确认卡 → 项目经理确认卡 → 生效。
生效后：交付件变灰只读、全景不等它（不出签署节点、所在阶段不因它卡住）、交付链不再起草它、
下游交付件不引用它（已写正文的下游章标“需更新”）；撤回定制项即恢复。主链必经的 D1～D4 不能整份去掉。
"""
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import Deliverable, Project, User
from app.project import customizations as cust
from app.project import panorama, runs

from .conftest import create_user, logged_in_client
from .test_a26_deliv import _new_project


@pytest.fixture()
def team():
    code = _new_project()
    users = [create_user(("consultant",), {code: "member"}), create_user(("consultant",), {code: "manager"})]
    clients = [logged_in_client(app, u) for u in users]
    yield code, *clients, users[1]
    for c in clients:
        c.__exit__(None, None, None)


def _base(code: str) -> str:
    return f"/api/projects/{code}/customizations"


def _resolve(c, card_id: int):
    r = c.post(f"/api/confirmations/{card_id}/resolve", json={"choice": "A"})
    assert r.status_code == 200, r.text


def _drop(member, mgr, code: str, text: str) -> dict:
    r = member.post(_base(code), json={"source": "chat", "text": text})
    assert r.status_code == 201, r.text
    item = r.json()["items"][0]
    assert item["kind"] == "structure" and item["action"] == "drop", item
    _resolve(member, item["card_id"])
    item = next(i for i in member.get(_base(code)).json()["items"] if i["id"] == item["id"])
    assert item["status"] == "pending_pm"
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert cust.dropped(db, p) == {}                          # 项目经理确认前不生效
    _resolve(mgr, item["card_id"])
    return item


def test_classify_drop() -> None:
    codes = {f"D{i}" for i in range(1, 9)}
    for text in ("本项目不做 D7", "去掉整份 D7", "D7 不要了"):
        p = cust.classify(text, codes)
        assert (p.kind, p.action, p.deliverable) == ("structure", "drop", "D7"), text
    assert cust.classify("D7 删除《附录》一章", codes).action == "remove"   # 去掉章节仍按章节处理
    assert cust.classify("不做 D9", codes).action != "drop"                   # 本产品没有的交付件不算


def test_main_chain_cannot_be_dropped(team):
    code, member, _, _ = team
    item = member.post(_base(code), json={"source": "chat", "text": "本项目不做 D3"}).json()["items"][0]
    assert item["status"] == "unacceptable" and "主链必经" in item["reason"] and not item["card_id"]


def test_drop_needs_manager_then_skipped_everywhere(team):
    code, member, mgr, mgr_user = team
    # 下游 D8 已有正文
    assert member.put(f"/api/projects/{code}/deliverables/D8/outline", json={"titles": ["汇报要点"]}).status_code == 200
    assert member.put(f"/api/projects/{code}/deliverables/D8/sections/1", json={"body": "BANK-A 汇报草稿"}).status_code == 201
    item = _drop(member, mgr, code, "本项目不做 D7")
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert cust.dropped(db, p) == {"D7": item["id"]}
        assert cust.downstream(db, p, "D7") == ["D8"]
        assert "roadmap" not in [s.key for s in runs.steps(db, p)]              # 交付链不再起草 D7
        assert "不得引用" in cust.prompt_block(db, p, "D8")                      # 下游不引用
        pano = panorama.build(db, p, db.scalar(select(User).where(User.username == mgr_user[0])))
        node = next(n for n in pano["nodes"] if n["id"] == "deliv:D7")
        assert node["status"] == "skip" and f"C-{item['id']}" in node["subtitle"]
        assert not any("D7" in n["id"] and n["id"] != "deliv:D7" for n in pano["nodes"])  # 不出签署、客户接收节点
        assert not any("deliv:D7" in (lk["from"], lk["to"]) for lk in pano["edges"])
    d8 = member.get(f"/api/projects/{code}/deliverables/D8").json()
    assert d8["sections"][0]["stale"]                                          # 下游已写正文标需更新
    assert member.get(f"/api/projects/{code}/deliverables/D7").json()["dropped"] == item["id"]
    ds = {d["code"]: d["dropped"] for d in member.get(f"/api/projects/{code}").json()["deliverables"]}
    assert ds["D7"] is True and ds["D8"] is False
    # 撤回即恢复
    assert member.post(f"{_base(code)}/{item['id']}/withdraw").status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert cust.dropped(db, p) == {}
        assert "roadmap" in [s.key for s in runs.steps(db, p)]
    assert member.get(f"/api/projects/{code}/deliverables/D7").json()["dropped"] is None


def test_signed_cannot_be_dropped(team):
    code, member, _, _ = team
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == "D6")).status = "signed"
        db.commit()
    item = member.post(_base(code), json={"source": "chat", "text": "本项目不做 D6"}).json()["items"][0]
    assert item["status"] == "unacceptable" and "已签署" in item["reason"]
