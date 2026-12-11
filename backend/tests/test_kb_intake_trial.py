"""#906 试用机投料箱：冒烟可撤回不留残留、去标识待确认写明原因并进我的任务、“现在最缺”显示中文章节名。"""
import json

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import deid_flow, intake
from app.main import app
from app.models import AuditLog, KbDeidReport, KbGap, KbItem, KbUpload, KbVersion
from app.services import jobs, storage

from .conftest import create_user, logged_in_client


@pytest.fixture()
def mem_storage(monkeypatch):
    objs: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, *a, **k: objs.__setitem__(key, data))
    monkeypatch.setattr(storage, "get", lambda area, key: objs[key])
    monkeypatch.setattr(storage, "delete", lambda area, key: objs.pop(key, None))
    monkeypatch.setattr(jobs, "enqueue", lambda *a, **k: 1)
    return objs


def _client(roles):
    return logged_in_client(app, create_user(roles))


def _upload(c, text: str, name: str = "smoke.md") -> int:
    r = c.post("/api/kb/intake", files={"file": (name, text.encode(), "text/markdown")})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ---- 1. 冒烟可撤回 ----

def test_uploader_withdraws_upload_and_leaves_nothing(mem_storage):
    c = _client(("consultant",))
    other = _client(("consultant",))
    try:
        uid = _upload(c, "# 冒烟测试-值班交接 906-1\n\n交接班时核对未闭环的一级事件。\n")
        with SessionLocal() as db:
            up = db.get(KbUpload, uid)
            up.parsed_key = up.object_key.rsplit("/", 1)[0] + "/parsed.json"
            mem_storage[up.parsed_key] = b"{}"
            db.add(KbDeidReport(upload_id=uid, status="pending", deid_key="intake/x/deid-1.json",
                                agent_status="ok", conclusion="通过", risk_level="低"))
            up.status = "deid_pending"
            db.commit()
        mem_storage["intake/x/deid-1.json"] = b"{}"
        assert other.delete(f"/api/kb/intake/{uid}").status_code == 404          # 别人的看不到
        r = c.delete(f"/api/kb/intake/{uid}")
        assert r.status_code == 204, r.text
        assert mem_storage == {}                                                 # 原件、解析、去标识结果都删了
        assert uid not in [u["id"] for u in c.get("/api/kb/intake").json()]
        with SessionLocal() as db:
            assert db.get(KbUpload, uid) is None
            assert not db.scalars(select(KbDeidReport).where(KbDeidReport.upload_id == uid)).all()
            a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.intake_withdraw")
                           .order_by(AuditLog.id.desc())).first()
            detail = json.loads(a.detail)
            assert detail["upload_id"] == uid and "冒烟" not in a.detail
    finally:
        c.__exit__(None, None, None)
        other.__exit__(None, None, None)


def test_withdraw_refused_once_drafted(mem_storage):
    c = _client(("consultant",))
    try:
        uid = _upload(c, "# 冒烟测试-值班交接 906-2\n\n交接班时核对未闭环的一级事件。\n")
        with SessionLocal() as db:
            db.get(KbUpload, uid).status = "deid_passed"
            item = KbItem(doc_id=f"KB-906{uid}", layer="L3", domain="OPS", product="SOC", doc_type="MTD", stage="通用")
            db.add(item)
            db.flush()
            db.add(KbVersion(item_id=item.id, version=1, upload_id=uid, status="draft", title="t", body="b",
                             source_type="project"))
            db.commit()
        assert c.delete(f"/api/kb/intake/{uid}").status_code == 409
    finally:
        c.__exit__(None, None, None)


def test_purge_command_cleans_matching_uploads(mem_storage, capsys):
    from app import cli

    c = _client(("consultant",))
    try:
        uid = _upload(c, "# 冒烟测试-值班交接 906-3\n\n交接班时核对未闭环的一级事件。\n")
        keep = _upload(c, "# 值班交接 906-4\n\n交接班时核对未闭环的一级事件。\n", name="复盘.md")
        user = c.get("/api/auth/me").json()["username"]
        assert cli.main(["kb-intake-purge", "--filename", "smoke.md", "--uploader", user, "--dry-run"]) == 0
        with SessionLocal() as db:
            assert db.get(KbUpload, uid) is not None
        assert cli.main(["kb-intake-purge", "--filename", "smoke.md", "--uploader", user]) == 0
        with SessionLocal() as db:
            assert db.get(KbUpload, uid) is None and db.get(KbUpload, keep) is not None
        assert "清理 1 份" in capsys.readouterr().out
    finally:
        c.__exit__(None, None, None)


# ---- 2. 去标识待确认写明原因 ----

def _up(sha: str = "0" * 64) -> KbUpload:
    return KbUpload(id=1, sha256=sha, uploaded_by="u1", parsed_key="p", status="deid_pending")


def _rep(**kw) -> KbDeidReport:
    base = {"status": "pending", "agent_status": "ok", "conclusion": "通过", "risk_level": "低",
            "manual_items": [], "combination_risks": [], "created_by": "u1"}
    return KbDeidReport(**{**base, **kw})


def test_pending_reason_explains_why_not_auto_passed(monkeypatch):
    monkeypatch.setattr(storage, "get", lambda area, key: b"{}")
    reason = deid_flow.pending_reason
    demo = _rep(agent_status="skipped", agent_note="未接入模型（演示模式）", conclusion="有条件通过",
                manual_items=["未接入模型，脱敏审查 Agent 没有复查，需人工逐段复核"])
    assert "未接入模型" in reason(_up(), demo)
    mock = _rep(conclusion="有条件通过", manual_items=["模拟模型：没有做真实审查，需人工复核"])
    assert "有条件通过" in reason(_up(), mock) and "模拟模型" in reason(_up(), mock)
    monkeypatch.setattr(get_settings(), "kb_deid_sample_rate", 1.0)
    assert "抽检" in reason(_up(), _rep())
    monkeypatch.setattr(get_settings(), "kb_deid_auto_pass", False)
    assert "关闭" in reason(_up(), _rep())
    assert "负责人" in reason(_up(), _rep(status="owner_pending"))


def test_list_and_my_tasks_carry_reason(mem_storage, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_deid_sample_rate", 0.0)
    # PostgreSQL 下库跨测试保留，前序测试留下的待确认件的解析结果不在本测试的存储桩里
    monkeypatch.setattr(storage, "get", lambda area, key: mem_storage.get(key, b"{}"))
    up_c = _client(("consultant",))
    admin = _client(("knowledge_admin",))
    try:
        uid = _upload(up_c, "# 值班交接 906-5\n\n交接班时核对未闭环的一级事件。\n")
        with SessionLocal() as db:
            up = db.get(KbUpload, uid)
            up.status, up.parsed_key = "deid_pending", "p906"
            mem_storage["p906"] = b"{}"
            db.add(_rep(upload_id=uid, created_by=up.uploaded_by, conclusion="有条件通过",
                        manual_items=["模拟模型：没有做真实审查，需人工复核"]))
            db.commit()
        row = next(u for u in admin.get("/api/kb/intake").json() if u["id"] == uid)
        assert "模拟模型" in row["pending_reason"]
        assert "模拟模型" in admin.get(f"/api/kb/intake/{uid}").json()["pending_reason"]
        card = next(t for t in admin.get("/api/my-tasks").json()["tasks"] if t["kind"] == "deid" and t["ref_id"] == uid)
        assert "#" not in card["title"], card["title"]          # 六期 #1199 #15：任务卡标题不带内部编号
        assert card["link"] == f"/kb/intake?id={uid}" and "模拟模型" in card["situation"]
    finally:
        up_c.__exit__(None, None, None)
        admin.__exit__(None, None, None)


# ---- 3. 现在最缺显示中文章节名 ----

def test_wanted_label_uses_chinese_chapter_and_keeps_key_for_tooltip():
    label = intake.gap_label("slot:SOC:d4-ch3-method")
    assert label.startswith("SOC · ") and "第 3 章" in label and "d4-ch3-method" not in label
    assert "ch3" not in label and "." not in label.split(" · ", 1)[1]
    with SessionLocal() as db:
        for g in db.scalars(select(KbGap)):
            db.delete(g)
        db.flush()                       # 先删后插：否则同一次 flush 先 INSERT，撞 uq_kb_gaps_gap_key
        db.add(KbGap(gap_key="slot:SOC:d4-ch3-method", need="方法", score=9, status="open", demand=6))
        db.commit()
        rows = intake.wanted(db)
    assert rows[0]["label"] == label and rows[0]["key"] == "SOC.d4-ch3-method"


def test_wanted_label_unknown_slot_has_no_internal_key():
    label = intake.gap_label("slot:SOC:SOC.MET.05-b")
    assert label == "SOC · 未登记章节" and "MET" not in label
