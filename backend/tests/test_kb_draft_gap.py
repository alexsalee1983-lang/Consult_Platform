"""六期 B48①：写稿时提示知识缺口——编辑器侧栏按本章槽位显示三态（可写 / 勉强 / 不能写 + 原因，只读 B70 对账；v4 定稿），
缺槽一键转成知识任务（写进缺口池，触发源“写稿缺槽”，同一项目同一槽位去重）。只用虚拟客户与打桩的对账结果。"""
import json
import secrets

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import acquisition as acq
from app.kb import gap_loop
from app.main import app
from app.models import AuditLog, KbGap
from app.project import kb_draft_gap, kb_writable

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project


def _result(tag: str) -> dict:
    """D4 第 1 章：依据缺（条款 8.1 缺、8.2 可用）、必填实践缺、可选方法缺、方法勉强、方法可用；第 2 章全可用。"""
    basis = {"slot": f"{tag}-basis", "title": "日志依据", "layer": "依据", "state": "missing", "required": True,
             "reasons": ["none"], "checkpoint": "X.1",
             "clauses": [{"fw": f"FW-{tag}", "clause": "8.1", "state": "missing"},
                         {"fw": f"FW-{tag}", "clause": "8.2", "state": "ok"}]}
    pit = {"slot": f"{tag}-pit", "layer": "实践", "state": "missing", "required": True, "reasons": ["none"],
           "checkpoint": "X.2"}
    opt = {"slot": f"{tag}-opt", "layer": "方法", "state": "missing", "required": False, "reasons": ["none"],
           "checkpoint": "X.3"}
    weak = {"slot": f"{tag}-weak", "layer": "方法", "state": "weak", "required": True, "reasons": ["untrusted"],
            "checkpoint": "X.4"}
    ok = {"slot": f"{tag}-ok", "layer": "方法", "state": "ok", "required": True, "reasons": [], "checkpoint": "X.5"}
    nomap = {"slot": f"{tag}-nomap", "layer": "依据", "state": "missing", "required": True, "reasons": ["none"],
             "checkpoint": "X.6", "no_mapping": True, "clauses": []}

    def ch(key: str, status: str, slots: list[dict]) -> dict:
        return {"chapter": f"SOC.{key}", "title": "", "status": status, "slots": slots}
    return {"industry": "银行", "jurisdiction": "CN", "chapter_list": [
        ch("D4.ch1", "blocked", [basis, pit, opt, weak, ok, nomap]), ch("D4.ch2", "writable", [ok])]}


@pytest.fixture
def stub(monkeypatch):
    tag = "b48" + secrets.token_hex(4)
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", _result(tag)))
    return tag


def test_slot_state_four_way():
    assert kb_draft_gap.slot_state({"state": "ok", "layer": "方法"}) == "ok"
    assert kb_draft_gap.slot_state({"state": "weak", "layer": "实践", "required": True}) == "weak"
    assert kb_draft_gap.slot_state({"state": "missing", "layer": "实践", "required": True}) == "blocked"
    assert kb_draft_gap.slot_state({"state": "missing", "layer": "依据"}) == "blocked"       # 依据缺一律不能写
    assert kb_draft_gap.slot_state({"state": "missing", "layer": "方法", "required": False}) == "weak"                # 可选缺只算勉强
    assert kb_draft_gap.LABEL == {"ok": "可写", "weak": "勉强", "blocked": "不能写"}
    assert "draft" in acq.KINDS and acq.KIND_LABELS["draft"] == "写稿缺槽"


def _code() -> tuple[str, tuple]:
    code = _new_project()
    member = create_user(("consultant",), {code: "member"})
    with logged_in_client(app, member) as c:
        assert c.put(f"{_base(code)}/outline", json={"titles": ["现状", "建议"]}).status_code == 200
    return code, member


def test_view_lists_chapter_slots(stub):
    code, member = _code()
    with logged_in_client(app, member) as c, logged_in_client(app, create_user(("consultant",))) as other:
        r = c.get(f"{_base(code)}/sections/1/kb-slots")
        assert r.status_code == 200
        j = r.json()
        assert (j["chapter"], j["status"], j["label"]) == ("SOC.D4.ch1", "blocked", "不能写")
        s = {x["slot"]: x for x in j["slots"]}
        assert [s[f"{stub}-{k}"]["state"] for k in ("basis", "pit", "opt", "weak", "ok", "nomap")] == [
            "blocked", "blocked", "weak", "weak", "ok", "blocked"]
        assert s[f"{stub}-basis"]["label"] == "不能写" and s[f"{stub}-basis"]["title"] == "日志依据"
        assert s[f"{stub}-basis"]["reasons"] == ["没有"] and s[f"{stub}-weak"]["reasons"] == ["不可信"]
        assert s[f"{stub}-nomap"]["reasons"] == ["没有", "找不到"]                          # 缺映射：知识侧找不到
        assert j["counts"] == {"ok": 1, "weak": 2, "blocked": 3}
        assert all(x["task"] == "pending" for x in j["slots"] if x["can_push"])
        assert not s[f"{stub}-ok"]["can_push"] and not s[f"{stub}-nomap"]["can_push"]       # 可写、缺映射不转
        assert "映射" in s[f"{stub}-nomap"]["note"]
        assert [x["state"] for x in j["slots"]][:3] == ["blocked", "blocked", "blocked"]     # 差的排前面
        two = c.get(f"{_base(code)}/sections/2/kb-slots").json()
        assert (two["status"], two["label"], two["counts"]["ok"]) == ("writable", "可写", 1)
        assert c.get(f"{_base(code)}/sections/9/kb-slots").status_code == 404               # 没有这一章
        assert other.get(f"{_base(code)}/sections/1/kb-slots").status_code == 404           # 非成员看不到项目


def test_push_records_draft_gap_dedup_per_project_slot(stub):
    code, member = _code()
    code2, member2 = _code()
    url = f"{_base(code)}/sections/1/kb-slots/{stub}-basis/gap"
    with logged_in_client(app, member) as c:
        r = c.post(url)
        assert r.status_code == 200
        s = {x["slot"]: x for x in r.json()["slots"]}
        assert s[f"{stub}-basis"]["task"] == "open" and s[f"{stub}-basis"]["task_label"] == "补齐中"
        assert s[f"{stub}-pit"]["task"] == "pending"                                         # 只转点的这一格
        assert c.post(url).status_code == 200                                                # 重复点不重复记
        assert c.post(f"{_base(code)}/sections/1/kb-slots/{stub}-pit/gap").status_code == 200
        assert c.post(f"{_base(code)}/sections/1/kb-slots/{stub}-ok/gap").status_code == 409     # 可写不用转
        assert c.post(f"{_base(code)}/sections/1/kb-slots/{stub}-nomap/gap").status_code == 409  # 缺映射
        assert c.post(f"{_base(code)}/sections/1/kb-slots/nope/gap").status_code == 404
    with logged_in_client(app, member2) as c2:                                               # 另一项目同槽位另记一次
        assert c2.post(f"{_base(code2)}/sections/1/kb-slots/{stub}-basis/gap").status_code == 200
    with logged_in_client(app, create_user(("consultant",))) as other:
        assert other.post(url).status_code == 404
    with SessionLocal() as db:
        basis = db.scalar(select(KbGap).where(KbGap.gap_key == f"FW-{stub}"))
        pit = db.scalar(select(KbGap).where(KbGap.gap_key == f"slot:SOC:{stub}-pit"))
        assert basis.kinds == {"draft": 2} and len(basis.events) == 2 and basis.status == "open"
        assert all(e.startswith("draft-") and code not in e for e in basis.events)          # 知识侧看不到项目代号
        assert pit.kinds == {"draft": 1} and pit.need == "实践" and basis.need == "法规"
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "project.kb_draft_gap",
                                                      AuditLog.project_code == code, AuditLog.result == "allowed")))
        assert len(logs) == 3 and json.loads(logs[0].detail)["gaps"] == 1
        assert all("FW-" not in x.detail and "日志依据" not in x.detail for x in logs)


def test_draft_gap_closes_when_reconcile_fills(stub):
    """写稿缺槽的缺口同业务需求缺口一样由对账关闭：对账看过且已可用 → 已入库。"""
    code, member = _code()
    with logged_in_client(app, member) as c:
        assert c.post(f"{_base(code)}/sections/1/kb-slots/{stub}-pit/gap").status_code == 200
    key = f"slot:SOC:{stub}-pit"
    with SessionLocal() as db:
        gap_loop._close_filled(db, set(), {key}, set(), actor="platform")
        g = db.scalar(select(KbGap).where(KbGap.gap_key == key))
        assert g.status == "closed" and g.close_reason == "published"
