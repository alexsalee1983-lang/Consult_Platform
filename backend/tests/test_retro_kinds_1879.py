"""六期 issue 1879（总成 v3.5 5.10，走查 A5、A6）：复盘沉淀候选四类、沉淀去向一行、基线候选一句。

- AC-p59-wrapup-15：预览只出四类——公司做法、常见坑、异议应答、黄金样例候选；题库改写不再列为候选。
- AC-p59-wrapup-16：提交后 retro.flow（已发布 / 退回 / 被引用）与投料箱“我投的”同源（kb.cite_archive）。
- AC-p59-wrapup-17：基线比对由结项程序自动做，生成“产品基线升版候选”卡，复盘只给条数，不进候选、不让人勾。
- 严格保护照旧不出候选、不生成基线候选（AC-p59-wrapup-10 / AC-strict-05 / AC-strict-09 不回退）。
只用虚拟客户（项目代号随机）。"""
from __future__ import annotations

from sqlalchemy import select

from app.core import audit
from app.core.db import SessionLocal
from app.kb import cite_archive, sign_calibration
from app.models import Agent, ChatLanding, Conversation, KbUpload, Project, RuntimeConfigItem, User
from app.models.survey import SurveyPrepItem
from app.project import closeout

from .test_retro import _seed_signed_d4, _u, pm, s3  # noqa: F401  （夹具复用）

FOUR = {"公司做法", "常见坑", "异议应答", "黄金样例候选"}


def _seed_objection(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).order_by(User.id.desc()))
        conv = Conversation(project_id=p.id, user_id=u.id, agent_code=db.scalar(select(Agent.code)),
                            prompt_version="v1")
        db.add(conv)
        db.flush()
        db.add(ChatLanding(project_id=p.id, conversation_id=conv.id, kind="objection", status="landed",
                           text=f"客户质疑 {code} 日志留存期不够：按 8.1.4 条款回应，已留存 6 个月。"))
        db.add(ChatLanding(project_id=p.id, conversation_id=conv.id, kind="objection", status="pending",
                           text="未落地的不算"))
        db.commit()
        audit.record(db, actor="pm", action=sign_calibration.ACTION, result="recorded", project_code=code,
                     ref=1, deliverable="D4", chapters={"k1": ["writable", 0.1]})


def _seed_rewrite(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(SurveyPrepItem(project_id=p.id, kind="question", code="Q1", origin="standard", control="8.1.4.1",
                              std_text="是否有安全管理制度？", text=f"{code} 是否有覆盖夜班的安全管理制度？"))
        db.commit()


def test_ac_wrapup_15_candidates_only_four_kinds(pm):  # noqa: F811
    code, c, _ = pm
    _seed_signed_d4(code)
    _seed_objection(code)
    _seed_rewrite(code)
    assert c.get(f"/api/projects/{code}/closeout").json()["retro"]["kinds"] == list(closeout.RETRO_KINDS)
    r = c.post(_u(code, "preview"))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    kinds = {i["kind_name"] for i in items}
    assert kinds == FOUR, kinds                                  # 四类都有，且只有四类
    assert all(code not in i["title"] + i["text"] for i in items)
    ob = [i for i in items if i["kind_name"] == "异议应答"]
    assert len(ob) == 1 and "日志留存期" in ob[0]["text"]
    gld = next(i for i in items if i["kind_name"] == "黄金样例候选")
    assert gld["deliverable"] == "D4" and "10%" in gld["text"]
    assert [i["kind_name"] for i in items] == sorted((i["kind_name"] for i in items), key=closeout.RETRO_KINDS.index)


def test_ac_wrapup_16_flow_same_source_as_my_uploads(pm, s3, monkeypatch):  # noqa: F811
    code, c, _ = pm
    _seed_signed_d4(code)
    items = c.post(_u(code, "preview")).json()["items"]
    retro = c.post(_u(code, "submit"), json={"items": items[:1]}).json()["retro"]
    uid = retro["upload_id"]
    assert retro["flow"] == {"published": 0, "returned": 0, "cited": 0}
    monkeypatch.setattr(cite_archive, "cited_by_upload", lambda db, ids: {i: 3 for i in ids})
    with SessionLocal() as db:
        db.get(KbUpload, uid).status = "deid_rejected"
        db.commit()
    flow = c.get(f"/api/projects/{code}/closeout").json()["retro"]["flow"]
    mine = next(u for u in c.get("/api/kb/intake").json() if u["id"] == uid)    # 投料箱“我投的”同一份投料
    assert flow["cited"] == mine["cited"] == 3
    assert flow["returned"] == 1 and mine["status"] == "deid_rejected"
    assert flow["published"] == int(mine["published"]) == 0


def test_ac_wrapup_17_baseline_candidates_one_line_not_checkable(pm):  # noqa: F811
    code, c, _ = pm
    _seed_rewrite(code)
    assert c.get(f"/api/projects/{code}/closeout").json()["retro"]["baseline_candidates"] == 0
    r = c.post(_u(code, "preview")).json()
    assert all(i["kind_name"] != "题库改写" for i in r["items"])     # 不让人勾
    assert r["retro"]["baseline_candidates"] == 1
    c.post(_u(code, "preview"))                                     # 再预览不重复出卡
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        draft = "- 标准题面：是否有安全管理制度？\n- 本项目改写：【客户】 是否有覆盖夜班的安全管理制度？"
        key = "tpl:" + closeout._baseline_sig(p, "Q1", draft)
        mine = list(db.scalars(select(RuntimeConfigItem).where(RuntimeConfigItem.key == key)))
        assert len(mine) == 1 and mine[0].value["trigger"] == closeout.BASELINE_TRIGGER
        assert mine[0].value["draft"] == draft and code not in mine[0].value["draft"]
    assert c.get(f"/api/projects/{code}/closeout").json()["retro"]["baseline_candidates"] == 1


def test_ac_wrapup_17_strict_no_baseline_candidates(pm):  # noqa: F811
    code, c, _ = pm
    _seed_rewrite(code)
    with SessionLocal() as db:
        db.scalar(select(Project).where(Project.code == code)).tier = "strict"
        db.commit()
    assert c.post(_u(code, "preview")).status_code == 409
    assert c.post(_u(code, "skip"), json={"reason": "严格保护项目不沉淀"}).status_code == 200
    retro = c.get(f"/api/projects/{code}/closeout").json()["retro"]
    assert retro["baseline_candidates"] == 0 and retro["can_submit"] is False
