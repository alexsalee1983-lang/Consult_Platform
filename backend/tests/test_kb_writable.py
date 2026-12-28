"""六期 A90、A91：交付件章节知识三态与把握不大的引用、质量评审提示与 ⛔ 章写理由驳回、项目页一行（知识 vs 客户资料）。
只用合成条目与虚拟客户；对账结果用打桩（repo 配置还没有新格式槽位），条目可信与时效走真实知识库。"""
import secrets
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.main import app
from app.models import Deliverable, KbItem, KbVersion, Project, User
from app.project import card_model, kb_writable, quality, review_issues

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project


def _result(product: str = "SOC") -> dict:
    """打桩的对账结果：D4 第 1 章不能写、第 2 章勉强、第 3 章可写；D5 第 1 章不能写（别的交付件）。"""
    def ch(key: str, status: str, slots: list[dict]) -> dict:
        return {"chapter": f"{product}.{key}", "title": "", "status": status, "slots": slots}
    miss = {"slot": "d4-basis", "layer": "依据", "state": "missing", "reasons": ["none"]}
    weak = {"slot": "d4-pit", "layer": "实践", "state": "weak", "reasons": ["untrusted"]}
    ok = {"slot": "d4-mtd", "layer": "方法", "state": "ok", "reasons": []}
    cells = {"NET": {"chapters": {"writable": 1, "weak": 1, "blocked": 1}},     # 控制域格子：不能写的章最多的是 OPS
             "OPS": {"chapters": {"writable": 0, "weak": 0, "blocked": 2}}}
    return {"industry": "银行", "jurisdiction": "CN", "rate": 33, "cells": cells, "chapter_list": [
        ch("D4.ch1", "blocked", [miss, ok]), ch("D4.ch2", "weak", [weak]), ch("D4.ch3", "writable", [ok]),
        ch("D4.ch9", "grey", []), ch("D5.ch1", "blocked", [miss])]}


@pytest.fixture
def stub(monkeypatch):
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", _result()))


def test_chapter_states_pure():
    st = kb_writable.chapter_states(_result(), "SOC", "D4")
    assert {k: v["status"] for k, v in st.items()} == {"SOC.D4.ch1": "blocked", "SOC.D4.ch2": "weak",
                                                       "SOC.D4.ch3": "writable"}     # 灰与别的交付件不出
    assert st["SOC.D4.ch1"]["label"] == "不能写" and st["SOC.D4.ch2"]["label"] == "勉强"
    assert st["SOC.D4.ch1"]["slots"] == [{"slot": "d4-basis", "layer": "依据", "state": "missing", "reasons": ["没有"]}]
    assert kb_writable.chapter_states(None, "SOC", "D4") == {}


def test_context_and_no_slots_means_grey(monkeypatch):
    code = _new_project()
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        assert kb_writable.context(db, p) == ("SOC", "银行", "CN")
        product, result = kb_writable._run(db, p)                  # #751：SOC 已全部新格式槽位，出对账结果
        assert product == "SOC" and result is not None and result["chapter_list"]
        monkeypatch.setattr(kb_writable.reconcile, "demands", lambda: {})
        product, result = kb_writable._run(db, p)                  # 产品没有新格式槽位：需求未定义，不读供给
        assert product == "SOC" and result is None


def _content(title: str, status: str = "current", eff: date | None = None) -> VersionContent:
    return VersionContent(title=title, body="## 8.1.5 集中管控\n\n应集中分析。", source_type="public",
                          source_detail="公开资料", ref_document="GB/T 22239", ref_version="2019", ref_status=status,
                          effective_date=eff)


def _publish(doc_type: str = "REF") -> str:
    expert, expert2, admin = (create_user(r) for r in (("knowledge_expert",), ("knowledge_expert",),
                                                       ("knowledge_admin",)))
    with SessionLocal() as db:
        u = {n: db.scalar(select(User).where(User.username == n)) for n in (expert[0], expert2[0], admin[0])}
        v = rv.new_item(db, u[expert[0]], ItemMeta(layer="L4", domain="OPS", product="GEN", doc_type=doc_type,
                                                   stage="通用", capabilities=["运营"], visible_roles=["consultant"]),
                        _content(f"可写标识 {secrets.token_hex(4)}"))
        rv.submit(db, u[expert[0]], v)
        rv.review(db, u[expert2[0]], v, "content", "approve")
        rv.review(db, u[admin[0]], v, "compliance", "approve")
        db.refresh(v)
        return v.item.doc_id


def _set(doc_id: str, grade: str | None = None, **ver) -> None:
    with SessionLocal() as db:
        i = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
        if grade is not None:
            i.grade = grade
        v = db.get(KbVersion, i.current_version_id)
        for k, x in ver.items():
            setattr(v, k, x)
        db.commit()


def test_ref_marks_follow_reconcile_rules():
    doc_id = _publish()
    with SessionLocal() as db:
        _set(doc_id, grade="candidate", auto_review="")
        assert kb_writable.ref_marks(db, {doc_id}) == {doc_id: "未经核验或专家认可"}
        _set(doc_id, grade="usable")
        assert kb_writable.ref_marks(db, {doc_id}) == {}                       # 达可信等级的现行依据：不标
        later = clock.today() + timedelta(days=30)
        _set(doc_id, ref_status="upcoming", effective_date=later)
        assert kb_writable.ref_marks(db, {doc_id}) == {doc_id: f"即将生效（{later}）"}
        _set(doc_id, ref_status="current", effective_date=None, review_date=clock.today() - timedelta(days=1))
        assert kb_writable.ref_marks(db, {doc_id}) == {}                       # B81：过了复审日先比对，不直接算过时
        _set(doc_id, recheck_state="pending")
        assert kb_writable.ref_marks(db, {doc_id}) == {doc_id: "过时，待复查"}  # 到期复核出异常才算过时
        assert kb_writable.ref_marks(db, {"L4-NOPE-NOPE-NOPE-999"}) == {}       # 解析不到的交给来源核对


def test_deliverable_view_and_review_issues(stub):
    doc_id = _publish()
    _set(doc_id, grade="candidate", auto_review="")
    code = _new_project()
    member = create_user(("consultant",), {code: "member"})
    with logged_in_client(app, member) as c, logged_in_client(app, create_user(("consultant",))) as other:
        c.put(f"{_base(code)}/outline", json={"titles": ["现状", "差距", "建议"]})
        assert c.put(f"{_base(code)}/sections/1", json={"body": "依据缺。[推断]"}).status_code == 201
        assert c.put(f"{_base(code)}/sections/2", json={"body": f"日志应集中分析 [{doc_id}]。"}).status_code == 201
        r = c.get(f"{_base(code)}/kb-writable")
        assert r.status_code == 200
        secs = {s["seq"]: s for s in r.json()["sections"]}
        assert [secs[i]["status"] for i in (1, 2, 3)] == ["blocked", "weak", "writable"]
        assert secs[2]["weak_refs"] == [{"ref": doc_id, "why": "未经核验或专家认可"}] and secs[1]["weak_refs"] == []
        assert other.get(f"{_base(code)}/kb-writable").status_code == 404     # 非成员看不到项目

    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == "D4"))
        issues = kb_writable.review_issues(db, p, d, quality.snapshot(d))
    by = {(i["location"][:5], i["severity"], i["rule"]) for i in issues}
    assert by == {("第 1 章", "阻断", "kb_blocked"), ("第 2 章", "建议", "kb_weak")}
    blocked = next(i for i in issues if i["rule"] == "kb_blocked")
    assert "d4-basis" in blocked["problem"] and quality.waivable(blocked)        # ⛔ 章：项目经理写理由可驳回
    assert all(not quality.waivable(i) for i in issues if i["rule"] == "kb_weak")  # 把握不大：只提示
    assert any(doc_id in i["problem"] for i in issues if i["rule"] == "kb_weak")
    assert review_issues.soft(blocked) and blocked["by"] == "rule"


def test_project_line_splits_knowledge_and_client(stub, monkeypatch):
    monkeypatch.setattr(card_model, "fact_cards", lambda db, p, status="open": [
        {"owner": "client"}, {"owner": "client"}, {"owner": "consultant"}])
    code = _new_project()
    with logged_in_client(app, create_user(("consultant",), {code: "member"})) as c, \
            logged_in_client(app, create_user(("consultant",))) as other:
        r = c.get(f"/api/projects/{code}/kb-line")
        assert r.status_code == 200
        j = r.json()
        assert (j["product"], j["chapters"], j["knowledge_blocked"], j["client_missing"]) == ("SOC", 4, 2, 2)
        assert j["blocked_chapters"] == ["SOC.D4.ch1", "SOC.D5.ch1"] and j["rate"] == 33
        assert (j["region"], j["cell"]) == ("中国大陆", "SOC:OPS")     # A91：点开定位到健康总览对应格子
        assert "chapter_list" not in j and "cells" not in j            # 不带知识侧明细
        assert other.get(f"/api/projects/{code}/kb-line").status_code == 404


def test_project_line_cell_pure():
    r = _result()
    assert kb_writable.focus_cell(r, "SOC") == "SOC:OPS"
    r["cells"]["OPS"]["chapters"]["blocked"] = 0
    assert kb_writable.focus_cell(r, "SOC") == "SOC:NET"                  # 没有不能写的章时取勉强可写最多的格
    assert kb_writable.focus_cell({"cells": {}}, "SOC") == "" and kb_writable.focus_cell(None, "SOC") == ""


def test_kb_updated_after_chapter_turns_writable(monkeypatch):
    """总成 6.8 A3：章节写正文时记下当时的知识状态；格子由“不能写 / 勉强”变“可写”后，工作台该章出“知识有更新”。"""
    state = {"now": _result()}
    monkeypatch.setattr(kb_writable, "_run", lambda db, p, eng=None: ("SOC", state["now"]))
    code = _new_project()
    member = create_user(("consultant",), {code: "member"})
    with logged_in_client(app, member) as c:
        c.put(f"{_base(code)}/outline", json={"titles": ["现状", "差距", "建议"]})
        for i in (1, 2, 3):
            assert c.put(f"{_base(code)}/sections/{i}", json={"body": f"第 {i} 章。[推断]"}).status_code == 201
        secs = {s["seq"]: s for s in c.get(f"{_base(code)}/kb-writable").json()["sections"]}
        assert not any(secs[i]["kb_updated"] for i in (1, 2, 3))      # 状态没变：不出
        state["now"] = {**_result(), "chapter_list": [
            {"chapter": f"SOC.D4.ch{i}", "title": "", "status": "writable", "slots": []} for i in (1, 2, 3)]}
        secs = {s["seq"]: s for s in c.get(f"{_base(code)}/kb-writable").json()["sections"]}
        assert [secs[i]["kb_updated"] for i in (1, 2, 3)] == [True, True, False]   # 原本可写的第 3 章不出
        assert c.put(f"{_base(code)}/sections/1", json={"body": "第 1 章，按新知识重写。[推断]"}).status_code == 201
        secs = {s["seq"]: s for s in c.get(f"{_base(code)}/kb-writable").json()["sections"]}
        assert [secs[i]["kb_updated"] for i in (1, 2)] == [False, True]             # 重写过即消失
