"""六期 #1606 A249（总成 v3.5 2.10 动作表“定稿”、2.11 第 7 条）：定稿按审阅分级。

POST /api/projects/{code}/deliverables/{dcode}/finalize 一个入口按级分流：
- 签 → 进定稿链（等同提交签署，顾问起草 → 项目经理复核 → 签署人签署），状态 review；
- 审 → 项目经理审核通过即定稿：各章当前版本须已通过（批量通过 / 逐条通过），否则 409 列出未通过章；
- 看 → 项目经理直接定稿；
- 免 → 程序产出，无定稿按钮，接口 409。
审计 deliverable.finalize 记件型、版本、审阅级、操作者，不记原文（红线 4）。虚拟客户数据。
"""
import json
from contextlib import contextmanager

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Deliverable, Project, SignOff

from .conftest import create_user, logged_in_client
from .test_quality import BODY1, BODY2, _draft, _review, model, team  # noqa: F401
from .test_review_tiers_1523 import OUTLINE, _agent_write, _profile, _url

pytestmark = pytest.mark.usefixtures("no_kb_slots")


def _status(code: str, dcode: str = "D4") -> str:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        return db.scalar(select(Deliverable.status).where(Deliverable.project_id == p.id, Deliverable.code == dcode))


def _audits(code: str) -> list[AuditLog]:
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.project_code == code,
                                                      AuditLog.action == "deliverable.finalize")
                               .order_by(AuditLog.id)))


def test_glance_finalized_directly_by_manager_only(team, monkeypatch):  # noqa: F811
    code, member, pm, _ = team
    _profile(monkeypatch, "glance")
    _draft(member, code)
    assert member.post(_url(code, "finalize")).status_code == 403              # 顾问不能直接定稿
    r = pm.post(_url(code, "finalize"))
    assert r.status_code == 200, r.text
    assert r.json()["result"] == "finalized" and r.json()["level"] == "glance"
    assert _status(code) == "signed"
    assert pm.post(_url(code, "finalize")).status_code == 409                  # 已定稿
    with SessionLocal() as db:
        s = db.scalars(select(SignOff).where(SignOff.action == "finalize").order_by(SignOff.id.desc())).first()
        assert s.comment == "glance"
    log = [x for x in _audits(code) if x.result == "allowed"][-1]
    detail = json.loads(log.detail)
    assert detail["level"] == "glance" and detail["deliverable"] == "D4" and "revision" in detail
    assert BODY1[:6] not in log.detail                                          # 不记原文


def test_glance_without_body_rejected(team, monkeypatch):  # noqa: F811
    code, _member, pm, _ = team
    _profile(monkeypatch, "glance")
    r = pm.post(_url(code, "finalize"))
    assert r.status_code == 409 and "正文" in r.json()["detail"]


def test_exempt_has_no_finalize(team, monkeypatch):  # noqa: F811
    code, member, pm, _ = team
    _profile(monkeypatch, "exempt")
    _draft(member, code)
    r = pm.post(_url(code, "finalize"))
    assert r.status_code == 409 and "免级" in r.json()["detail"]
    assert _status(code) != "signed"


def test_review_needs_all_sections_passed(team, monkeypatch):  # noqa: F811
    code, member, pm, _ = team
    _profile(monkeypatch, "review", outline=OUTLINE)
    assert member.put(_url(code, "outline"), json={"titles": OUTLINE}).status_code == 200
    username = member.get("/api/auth/me").json()["username"]
    _agent_write(code, 1, BODY1, username)
    _agent_write(code, 2, BODY2, username)
    assert member.put(_url(code, "sections/2"), json={"body": BODY2 + "顾问补一句。"}).status_code == 201
    assert pm.post(_url(code, "review/bulk-pass")).status_code == 200          # 第 1 章与基线一致，批量通过
    r = pm.post(_url(code, "finalize"))
    assert r.status_code == 409 and "第 2 章" in r.json()["detail"]             # 差异段还没逐条通过
    assert member.post(_url(code, "finalize")).status_code == 403              # 审级由项目经理审核
    assert pm.post(_url(code, "review/pass"), json={"seq": 2}).status_code == 200
    r = pm.post(_url(code, "finalize"))
    assert r.status_code == 200 and r.json()["result"] == "finalized" and r.json()["level"] == "review"
    assert _status(code) == "signed"


def test_sign_goes_into_sign_chain(team, model):  # noqa: F811
    code, member, pm, _ = team
    _draft(member, code)
    r = member.post(_url(code, "finalize"))                                    # 签级：没评审过，门禁拦
    assert r.status_code == 409
    _review(member, code)
    r = member.post(_url(code, "finalize"))
    assert r.status_code == 200, r.text
    assert r.json()["result"] == "submitted" and r.json()["level"] == "sign"
    assert _status(code) == "review"                                           # 进定稿链，等项目经理签署
    assert member.post(_url(code, "finalize")).status_code == 409


def test_non_member_404(team):  # noqa: F811
    code, *_ = team
    outsider = create_user(("consultant",))

    @contextmanager
    def client():
        c = logged_in_client(app, outsider)
        try:
            yield c
        finally:
            c.__exit__(None, None, None)

    with client() as c:
        assert c.post(_url(code, "finalize")).status_code == 404
