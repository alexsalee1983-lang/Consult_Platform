"""六期 A152（#967）：审计日志页——结果全值筛选（含 denied）、起止时间、CSV 导出（记 audit.export）、
类别与中文名接口（新增 action 没登记中文名即失败）、最近自动校验、备份链头、校验失败给业务负责人推任务卡。"""
import ast
import csv
import io
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app import worker
from app.core import audit, audit_names
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, User
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client

APP = Path(__file__).resolve().parents[1] / "app"
PAT = re.compile(r"^[a-z][a-z_0-9]*(\.[a-z_0-9]+)+$")


def _backend_actions() -> set[str]:
    """后端写入的全部 action：audit.record(action=...) 里的字面量、模块常量，以及调用 audit.record 的文件里
    形如“已知前缀.xxx”的字符串字面量（经函数参数转一手的 action）。"""
    acts: set[str] = set()
    lits: set[str] = set()
    for p in APP.rglob("*.py"):
        src = p.read_text(encoding="utf-8")
        if "audit.record" not in src:
            continue
        tree = ast.parse(src)
        consts = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign)
                  and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
                  for t in n.targets if isinstance(t, ast.Name)}
        for n in ast.walk(tree):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "record"
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == "audit"):
                for k in n.keywords:
                    if k.arg != "action":
                        continue
                    for c in ast.walk(k.value):
                        if isinstance(c, ast.Constant) and isinstance(c.value, str) and PAT.match(c.value):
                            acts.add(c.value)
                        elif isinstance(c, ast.Name) and c.id in consts:
                            acts.add(consts[c.id])
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and PAT.match(n.value):
                lits.add(n.value)
    known = {a.split(".")[0] for a in acts}
    lits = {s for s in lits if s.split(".")[0] in known
            and not re.search(r"\.(txt|md|py|docx|xlsx|csv|json|html|pdf|pptx)$", s)}
    return acts | lits | {"backup.create", "backup.restore"}       # cli 用 f"backup.{op}"，op 只有这两个


def test_every_backend_action_has_chinese_name():
    acts = _backend_actions()
    assert len(acts) > 200
    missing = sorted(a for a in acts if a not in audit_names.NAMES)
    assert not missing, f"这些审计 action 没有中文名，请在 app/core/audit_names.py 的 NAMES 登记：{missing}"
    assert all(audit_names.prefix_label(a) for a in acts)


def test_every_backend_result_has_label():
    used = set()
    for p in APP.rglob("*.py"):
        # 只看审计调用里的 result，别的模型字段（如会议确认项 result="correction"）不算
        used |= set(re.findall(r'record\((?:[^()]|\([^()]*\))*?result="([a-z_]+)"', p.read_text(encoding="utf-8")))
    labels = {v for v, _, _ in audit_names.RESULTS}
    assert used - labels == set()


@pytest.fixture()
def auditor():
    c = logged_in_client(app, create_user(("security_auditor",)))
    yield c
    c.__exit__(None, None, None)


def _rec(action: str, result: str = "allowed", **kw) -> None:
    with SessionLocal() as db:
        audit.record(db, actor="t967", action=action, result=result, **kw)


def test_meta_lists_prefixes_results_and_names(auditor):
    r = auditor.get("/api/audit/meta")
    assert r.status_code == 200, r.text
    m = r.json()
    pre = dict((p["value"], p["label"]) for p in m["prefixes"])
    assert pre["project.deletion."] == "资料删除" and pre["project."] == "项目（立项、成员、删除）"
    for p in ("kb.", "deliverable.", "survey.", "run.", "policy_pack.", "job.", "backup.", "quality_incident."):
        assert p in pre
    res = {x["value"]: x for x in m["results"]}
    assert res["denied"]["label"] == "越权被拒" and res["denied"]["tone"] == "danger"
    assert m["names"]["project.deletion.done"] == "资料删除完成"
    assert m["detail_keys"]["ip"] == "来源地址"


def test_denied_can_be_filtered(auditor):
    _rec("project.read", "denied", reason="not_member")
    rows = auditor.get("/api/audit", params={"result": "denied"}).json()
    assert rows and all(r["result"] == "denied" for r in rows)
    assert any(r["action"] == "project.read" for r in rows)


def test_since_until(auditor):
    _rec("kb.search", n=1)
    now = datetime.now(timezone.utc)
    rows = auditor.get("/api/audit", params={"since": (now - timedelta(minutes=5)).isoformat(),
                                              "action": "kb.search"}).json()
    assert rows
    rows = auditor.get("/api/audit", params={"until": (now - timedelta(days=30)).isoformat(),
                                              "action": "kb.search"}).json()
    assert rows == []


def test_export_csv_follows_filters_and_is_audited(auditor):
    _rec("survey.pack", "ok", length=12, sha256="ab" * 32)
    r = auditor.get("/api/audit/export", params={"action": "survey.", "result": "ok"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0][:6] == ["编号", "时间", "操作人", "操作", "操作代码", "结果"]
    body = rows[1:]
    assert body and all(x[4].startswith("survey.") for x in body)
    assert any(x[3] == "调研包" for x in body)
    with SessionLocal() as db:
        last = db.scalar(select(AuditLog).where(AuditLog.action == "audit.export").order_by(AuditLog.id.desc()))
    d = json.loads(last.detail)
    assert d["rows"] == len(body) and d["filters"]["action"] == "survey."


GOOD = audit.VerifyResult(True, 10, 0, 9, "d" * 64)


def test_status_shows_latest_auto_verify(auditor, monkeypatch):
    monkeypatch.setattr(audit, "verify_chain", lambda db, expect_head=None: GOOD)
    worker._verify_audit()
    s = auditor.get("/api/audit/status").json()
    assert s["auto"]["ok"] is True and s["auto"]["at"]
    assert s["alert"] is None


def test_backup_heads_for_dropdown(auditor):
    h = "c" * 64
    _rec("backup.create", stamp="20270110T020000Z", head_id=7, head_hash=h, bytes=10)
    heads = auditor.get("/api/audit/heads").json()
    assert heads[0]["head_hash"] == h and heads[0]["stamp"] == "20270110T020000Z"


def _lead() -> User:
    name, *_ = create_user(("project_lead",))
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        db.expunge(u)
        return u


def _chain_cards(user: User) -> list[mt.Task]:
    with SessionLocal() as db:
        return [t for t in mt.collect(db, user) if t.kind == "audit_chain"]


def test_chain_failure_pushes_card_to_lead_and_red_bar(auditor, monkeypatch):
    lead = _lead()
    bad = audit.VerifyResult(False, 10, 0, 9, "d" * 64, 12377, "与上一条的哈希对不上（上一条被删除、改动，或本条被插入）")
    monkeypatch.setattr(audit, "verify_chain", lambda db, expect_head=None: bad)
    worker._verify_audit()
    [c] = _chain_cards(lead)
    assert "12377" in c.title and c.group == "exception" and c.layer_on(datetime.now().date()) == "today"
    s = auditor.get("/api/audit/status").json()
    assert s["alert"]["error_id"] == 12377 and s["auto"]["ok"] is False
    # 审计员不收任务卡（三权分立：审计员没有“我的任务”）；其他业务角色也不收
    name, *_ = create_user(("consultant",))
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        assert not [t for t in mt.collect(db, u) if t.kind == "audit_chain"]
    # 链恢复完整（例如从备份恢复后再校验）：卡和红条自动消失
    monkeypatch.setattr(audit, "verify_chain", lambda db, expect_head=None: GOOD)
    worker._verify_audit()
    assert _chain_cards(lead) == []
    assert auditor.get("/api/audit/status").json()["alert"] is None


def test_new_endpoints_auditor_only():
    c = logged_in_client(app, create_user(("project_lead",)))
    try:
        for path in ("/api/audit/meta", "/api/audit/export", "/api/audit/status", "/api/audit/heads"):
            assert c.get(path).status_code == 403, path
    finally:
        c.__exit__(None, None, None)


def test_lead_readonly_chain_entry(auditor, monkeypatch):
    """D37 选 A：业务负责人有审计页只读入口，只看哈希链状态与失败条目摘要；卡点开即定位到该页。"""
    cred = create_user(("project_lead",))
    with SessionLocal() as db:
        lead = db.scalar(select(User).where(User.username == cred[0]))
        db.expunge(lead)
    bad = audit.VerifyResult(False, 10, 0, 9, "d" * 64, 4242, "与上一条的哈希对不上（上一条被删除、改动，或本条被插入）")
    monkeypatch.setattr(audit, "verify_chain", lambda db, expect_head=None: bad)
    worker._verify_audit()
    [c] = _chain_cards(lead)
    assert c.link == ""   # 工作项 1236：只读页下线，卡片自带摘要，不再跳转
    client = logged_in_client(app, cred)
    s = client.get("/api/audit/chain-status").json()
    assert s["alert"]["error_id"] == 4242 and s["auto"]["ok"] is False
    assert set(s["alert"]) == {"at", "ok", "actor", "checked", "head_id", "error_id"}  # 只有摘要，不含记录原文
    # 只读入口不放开完整审计日志
    assert client.get("/api/audit").status_code == 403
    assert client.get("/api/audit/status").status_code == 403
    monkeypatch.setattr(audit, "verify_chain", lambda db, expect_head=None: GOOD)
    worker._verify_audit()
    assert client.get("/api/audit/chain-status").json()["alert"] is None
