"""六期 B49②：当下一问（docs/交付链人机分工与页面.md 第九节 6 ②）。

签署、结项、处理确认卡时选择与推荐不同（没按推荐、我来定、方案取舍）落一道一句话题（模板选项，末项“跳过”），
作为“补经验”任务卡进本人“我的任务”（≤ 15 分钟，负责人 12-08：不弹窗），不阻塞原操作；题面不显示交付件编号；
每人每周封顶（规则配置 ASK_NOW_WEEKLY_CAP，默认 3），同主题 30 天不重问，严格档与未同意回流不问；
答案按“触发:主题”汇进萃取候选（signal=ask_now），证据只有项目数、产品、章节，专家一键认可 / 改 / 不认。
开关跟 SILENT_MINING。虚拟客户，模型打桩。"""
import secrets
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import AskNowQuestion, AuditLog, Confirmation, Deliverable, ExtractionQuestion, KbUpload, Project, User
from app.project import ask_now
from app.project import extraction_trigger as et
from app.services import storage

from .conftest import create_user, logged_in_client
from .test_a26_deliv import _draft, _review, _url, model, team  # noqa: F401  model、team 是 fixture

NOW = datetime(2026, 12, 2, 2, 0, tzinfo=timezone.utc)
OPTS = [{"key": "A", "text": "按方案一写"}, {"key": "B", "text": "按方案二写"}]


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setattr(get_settings(), "f4_revision_mining", True)
    monkeypatch.setattr(get_settings(), "silent_mining", True)
    monkeypatch.setattr(et, "_experts", lambda db: [])
    with SessionLocal() as db:
        db.execute(delete(AskNowQuestion))
        db.execute(delete(ExtractionQuestion))
        db.commit()


def _project(tier: str = "standard", flowback: bool = True) -> Project:
    with SessionLocal() as db:
        p = Project(code=f"B49-{secrets.token_hex(3).upper()}", service="SOC 运营体系设计", industry="银行",
                    tier=tier, flowback_allowed=flowback)
        p.deliverables = [Deliverable(code="D4", title="差距分析报告")]
        db.add(p)
        db.commit()
        db.refresh(p)
        db.expunge(p)
        return p


def _user(roles=("consultant",), projects=None) -> tuple[tuple, int]:
    u = create_user(roles, projects)
    with SessionLocal() as db:
        return u, db.scalar(select(User.id).where(User.username == u[0]))


def _offer(uid: int, p: Project, trigger: str = "override", topic: str = "范围确认", now: datetime = NOW):
    with SessionLocal() as db:
        return ask_now.offer(db, db.get(User, uid), db.get(Project, p.id), trigger, topic, "D4.2", now=now)


def test_off_by_default(monkeypatch):
    assert get_settings().model_fields["ask_now_weekly_cap"].default == 3
    monkeypatch.setattr(get_settings(), "silent_mining", False)
    p = _project()
    _, uid = _user()
    assert _offer(uid, p) is None
    monkeypatch.setattr(get_settings(), "f4_revision_mining", True)
    monkeypatch.setattr(get_settings(), "silent_mining", True)
    monkeypatch.setattr(get_settings(), "app_env", "prod")
    assert _offer(uid, p) is None


def test_offer_template_no_client_text_and_caps(on, monkeypatch):
    p = _project()
    _, uid = _user()
    q = _offer(uid, p)
    assert q and q["options"][-1] == "跳过" and 3 <= len(q["options"]) <= 4
    assert "范围确认" in q["question"] and p.code not in q["question"] and "银行" not in q["question"]
    assert _offer(uid, p) is None                                    # 同触发同主题 30 天不重问
    assert _offer(uid, p, "sign", "D4") and _offer(uid, p, "closeout", "SOC")
    assert _offer(uid, p, "self", "补资料") is None                   # 每人每周 3 题封顶
    assert _offer(uid, p, "self", "补资料", now=NOW + timedelta(days=7))   # 下周再问
    monkeypatch.setattr(get_settings(), "ask_now_weekly_cap", 0)
    assert _offer(uid, p, "tradeoff", "D5", now=NOW + timedelta(days=14)) is None
    _, uid2 = _user()
    assert _offer(uid2, _project(tier="strict")) is None             # 严格档不问
    assert _offer(uid2, _project(flowback=False)) is None            # 未同意回流不问


def test_answer_merges_into_candidate_and_endorse(on, monkeypatch):
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, ct: None)
    monkeypatch.setattr(storage, "stat", lambda area, key: None)       # #1586 版式认可卡来源读模板索引
    (u1, uid1), (u2, uid2) = _user(), _user()
    expert, eid = _user(("knowledge_expert",))
    monkeypatch.setattr(et, "_experts", lambda db: [eid])
    a1, a2 = _offer(uid1, _project()), _offer(uid2, _project())
    with logged_in_client(app, u1) as c:
        assert c.get(f"/api/ask-now/{a2['id']}").status_code == 404     # 别人的
        assert c.get(f"/api/ask-now/{a1['id']}").json()["options"][-1] == "跳过"
        assert c.post(f"/api/ask-now/{a2['id']}/answer", json={"choice": 0}).status_code == 404   # 别人的
        assert c.post(f"/api/ask-now/{a1['id']}/answer", json={"choice": 7}).status_code == 422
        r = c.post(f"/api/ask-now/{a1['id']}/answer", json={"choice": 1})
        assert r.status_code == 200 and r.json()["status"] == "answered"
        assert c.post(f"/api/ask-now/{a1['id']}/answer", json={"choice": 1}).status_code == 409
    with logged_in_client(app, u2) as c:
        assert c.post(f"/api/ask-now/{a2['id']}/answer", json={"choice": 1}).status_code == 200
    with SessionLocal() as db:
        qs = list(db.scalars(select(ExtractionQuestion).where(ExtractionQuestion.signal == "ask_now")))
        assert len(qs) == 1 and qs[0].topic == "override:范围确认" and qs[0].projects == 2
        assert qs[0].status == "asked" and qs[0].assignee_id == eid
        qid = qs[0].id
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "b49.ask_now.answer")))
        assert logs and all("范围确认" not in str(x.detail) for x in logs)
    with logged_in_client(app, expert) as c:
        task = next(t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "extraction")
        assert task["action"] == "去认可" and task["title"].startswith("顾问补经验")
        q = c.get("/api/extraction/questions").json()["questions"][0]
        assert "公司惯例做法不同" in q["candidate"] and "2 个项目" in q["candidate"] and "SOC" in q["candidate"]
        assert "D4.2" in q["candidate"]
        r = c.post(f"/api/extraction/questions/{qid}/endorse")
        assert r.status_code == 200, r.text
    with SessionLocal() as db:
        assert db.get(KbUpload, r.json()["upload_id"]).filename.startswith("静默萃取-ask_now")


def test_skip_option_does_not_create_candidate(on):
    u, uid = _user()
    a = _offer(uid, _project(), now=datetime.now(timezone.utc))
    with logged_in_client(app, u) as c:
        card = [t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "ask_now"]
        assert [t["ref_id"] for t in card] == [a["id"]]
        assert card[0]["title"] == a["question"] and card[0]["action"] == "去回答" and card[0]["minutes"] <= 15
        r = c.post(f"/api/ask-now/{a['id']}/answer", json={"choice": len(a["options"]) - 1})
        assert r.json()["status"] == "skipped"
        assert not [t for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "ask_now"]
    with SessionLocal() as db:
        assert not db.scalar(select(ExtractionQuestion.id).where(ExtractionQuestion.signal == "ask_now"))


def _card(code: str, kind: str, recommendation: str = "") -> int:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        c = Confirmation(project_id=p.id, kind=kind, title=f"{kind}测试卡", agent="方案设计 Agent",
                         deliverable_code="D4", options=OPTS, recommendation=recommendation, section_seq=2,
                         status="open")
        db.add(c)
        db.commit()
        return c.id


def _triggers(username: str) -> list[str]:
    with SessionLocal() as db:
        uid = db.scalar(select(User.id).where(User.username == username))
        return sorted(db.scalars(select(AskNowQuestion.trigger).where(AskNowQuestion.user_id == uid)))


def test_hooks_on_card_sign_and_never_block(on, team, model):  # noqa: F811
    code, names, member, mgr, _ = team
    follow = _card(code, "范围确认", "A")
    over = _card(code, "补资料", "A")
    self_ = _card(code, "发现表确认", "A")
    trade = _card(code, "方案取舍", "A")
    assert member.post(f"/api/confirmations/{follow}/resolve", json={"choice": "A"}).status_code == 200
    assert _triggers(names[0]) == []                                 # 按推荐选不问
    assert member.post(f"/api/confirmations/{over}/resolve",
                       json={"choice": "B", "resolution": "客户已有同类制度"}).status_code == 200
    assert member.post(f"/api/confirmations/{self_}/resolve", json={"resolution": "现场再定"}).status_code == 200
    assert member.post(f"/api/confirmations/{trade}/resolve", json={"choice": "A"}).status_code == 200
    assert _triggers(names[0]) == ["override", "self", "tradeoff"]
    cards = [t for t in member.get("/api/my-tasks").json()["tasks"] if t["kind"] == "ask_now"]
    assert len(cards) == 3 and all("D4" not in t["title"] for t in cards)      # 顾问界面不显示交付件编号
    assert any("现状评估报告" in t["title"] for t in cards)
    _draft(member, code)
    _review(member, code)
    assert member.post(_url(code, "D4", "signoff/submit"), json={}).status_code == 200
    assert mgr.post(_url(code, "D4", "signoff/sign"), json={}).status_code == 200
    assert _triggers(names[1]) == ["sign"]
    get_settings().ask_now_weekly_cap = 0                            # 问满了：原操作照常
    try:
        _card(code, "方案取舍", "A")
        cid = _card(code, "方案取舍", "A")
        assert mgr.post(f"/api/confirmations/{cid}/resolve", json={"choice": "B", "resolution": "预算"}).status_code == 200
    finally:
        get_settings().ask_now_weekly_cap = 3
    assert _triggers(names[1]) == ["sign"]
