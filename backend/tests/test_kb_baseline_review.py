"""六期 C8（#2157）：产品基线差异审阅卡。每个基线候选一张卡、进后补清单；专家看差异、认可 / 退回；不批不驳候选。"""
import uuid

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import backfill_list as bl
from app.kb import baseline_review as br
from app.main import app
from app.models import AuditLog, KbExpertProfile, RuntimeConfigVersion
from app.services import owner_gate

from .conftest import create_user, logged_in_client

DRAFT = "- 标准题面：是否制定数据分类分级制度？\n- 本项目改写：是否制定并发布数据分类分级制度（BANK-A 版）？"


def _propose(kind: str = "题库", target: str = "DSG") -> int:
    with SessionLocal() as db:
        v, created = owner_gate.propose_template(db, owner_gate.PLATFORM, uuid.uuid4().hex[:16], {
            "target": target, "trigger": "项目里改过", "kind": kind, "draft": DRAFT, "basis": ["DSG.A1"], "agent": ""})
        assert created
        return v.id


def _cards() -> dict[int, dict]:
    with SessionLocal() as db:
        return {c["ref_id"]: c for c in br.cards(db)}


def test_diff_lines_left_current_right_candidate():
    assert br.diff_lines(DRAFT) == ["-是否制定数据分类分级制度？", "+是否制定并发布数据分类分级制度（BANK-A 版）？"]
    assert br.diff_lines("新增一题\n\n再一题") == ["+新增一题", "+再一题"]


def test_one_card_per_candidate_and_in_backfill():
    vid = _propose()
    other = _propose(kind="报告段落")              # 不属产品基线类别，不出卡
    with SessionLocal() as db:   # 同指纹再提不重复出候选，也就不重复出卡
        i = db.scalar(select(owner_gate.RuntimeConfigItem).where(owner_gate.RuntimeConfigItem.version_id == vid))
        _, created = owner_gate.propose_template(db, owner_gate.PLATFORM, i.key[len(owner_gate.TPL):], dict(i.value))
    assert not created
    cs = _cards()
    assert vid in cs and other not in cs
    c = cs[vid]
    assert c["baseline"] == "问卷" and c["product"] == "DSG" and c["link"] == f"/kb/card/baseline?ref={vid}"
    assert c["diff"][0].startswith("-") and c["diff"][1].startswith("+")
    with SessionLocal() as db:
        rows = [r for r in bl.entries(db) if r["key"] == f"b{vid}"]
    assert len(rows) == 1 and rows[0]["kind"] == "baseline" and rows[0]["link"] == c["link"]


def test_assigned_to_product_expert():
    expert = create_user(("knowledge_expert",))[0]
    code = "Z" + uuid.uuid4().hex[:5].upper()
    with SessionLocal() as db:
        db.add(KbExpertProfile(username=expert, products=[code], industries=[]))
        db.commit()
    vid = _propose(target=code)
    assert _cards()[vid]["experts"] == [expert]
    with SessionLocal() as db:
        row = next(r for r in bl.entries(db) if r["key"] == f"b{vid}")
    assert row["assignee"] == expert


def test_accept_and_return_keep_candidate_pending():
    a, b = _propose(), _propose()
    c = logged_in_client(app, create_user(("knowledge_expert",)))
    r = c.get("/api/kb/baseline-review")
    assert r.status_code == 200 and a in {x["ref_id"] for x in r.json()["cards"]}
    assert c.post(f"/api/kb/baseline-review/{b}", json={"decision": "return"}).status_code == 422   # 退回须写理由
    assert c.post(f"/api/kb/baseline-review/{a}", json={"decision": "accept"}).json()["decision_name"] == "认可"
    assert c.post(f"/api/kb/baseline-review/{b}", json={"decision": "return", "reason": "改写不通用"}).status_code == 200
    assert c.post(f"/api/kb/baseline-review/{a}", json={"decision": "accept"}).status_code == 409   # 审过不能再审
    assert c.post("/api/kb/baseline-review/999999", json={"decision": "accept"}).status_code == 404
    c.close()
    cs = _cards()
    assert a not in cs and b not in cs
    with SessionLocal() as db:
        keys = {r["key"] for r in bl.entries(db)}
        assert f"b{a}" not in keys and f"b{b}" not in keys
        for vid in (a, b):          # 不批不驳：批不批仍归业务负责人
            assert db.get(RuntimeConfigVersion, vid).status == owner_gate.PENDING
        label = owner_gate.card(db, db.get(RuntimeConfigVersion, b))["items"][0]["label"]
        assert label.endswith("产品专家退回")
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "template.baseline_review")))
        assert logs and all("改写不通用" not in str(x.detail) for x in logs)    # 理由只记长度


def test_roles():
    vid = _propose()
    for roles, code in ((("knowledge_admin",), 403), (("consultant",), 403)):
        c = logged_in_client(app, create_user(roles))
        assert c.post(f"/api/kb/baseline-review/{vid}", json={"decision": "accept"}).status_code == code
        c.close()
    c = logged_in_client(app, create_user(("knowledge_admin",)))
    assert c.get("/api/kb/baseline-review").status_code == 200
    c.close()
