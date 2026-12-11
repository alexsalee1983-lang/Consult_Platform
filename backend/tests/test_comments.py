"""五期 A22：写稿助手 v3——评审意见挂原文（app/project/comments.py）。

三类意见（异构评审、专家驳回、客户批注）按章、段挂到原文；逐条采纳 / 不采纳（不采纳要理由，理由过 guard）；
客户意见卡按原卡处理；处理结果进 F4 特征（source=comment）；审计不记意见和理由原文；非成员 404。"""
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, Confirmation, Project, QualityReview, ReviewWaiver, RevisionFeature, SignOff, User
from app.project import comments, confirmations
from app.project import deliverables as dsvc

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project

BODY1 = "现状：值班交接仍为纸质记录。\n\n夜间值班的事件升级路径没有书面规定，白班与夜班交接要点不统一。"
BODY2 = "差距：缺少事件分级标准。\n\n整改建议：三个月内建立分级标准并组织演练。"


@pytest.fixture()
def proj(monkeypatch):
    monkeypatch.setattr(get_settings(), "f4_revision_mining", True)
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    assert c.put(f"{_base(code)}/outline", json={"titles": ["现状概述", "主要差距"]}).status_code == 200
    assert c.put(f"{_base(code)}/sections/1", json={"body": BODY1}).status_code == 201
    assert c.put(f"{_base(code)}/sections/2", json={"body": BODY2}).status_code == 201
    _seed(code, user[0])
    yield code, c
    c.__exit__(None, None, None)


def _seed(code: str, name: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        d = dsvc.require_deliverable(db, p, "D4")
        issues = [
            {"severity": "重要", "location": "第 1 章 第 2 段", "dimension": "完整性", "problem": "升级路径没写时限",
             "suggestion": "补充升级时限", "by": "agent"},
            {"severity": "阻断", "location": "第 2 章", "dimension": "依据", "problem": "“三个月内建立分级标准”缺依据",
             "suggestion": "引用证据", "by": "agent"},
            {"severity": "阻断", "location": "全文", "dimension": "资质", "problem": "规则问题", "suggestion": "",
             "by": "rule"},
        ]
        db.add(QualityReview(project_id=p.id, deliverable_id=d.id, revision=d.revision, status="done", issues=issues,
                             created_by=name, model="model-b"))
        db.add(SignOff(project_id=p.id, deliverable_id=d.id, action="return", revision=d.revision,
                       comment="第 2 章事件分级标准写得太笼统", actor="expert1"))
        db.commit()
        user = db.scalar(select(User).where(User.username == name))
        confirmations.create_feedback(db, user, p, d, [(1, "白班与夜班交接要点请写具体"), (None, "整体语气平和些")])


def _items(c, code: str, **params) -> list[dict]:
    r = c.get(f"{_base(code)}/comments", params=params)
    assert r.status_code == 200, r.text
    return r.json()["items"]


def test_anchor_by_quote_paragraph_number_and_overlap():
    paras = comments.paragraphs(BODY1)
    assert len(paras) == 2
    assert comments.anchor("“值班交接仍为纸质”不够具体", paras) == 0
    assert comments.anchor("第 2 段太长", paras) == 1
    assert comments.anchor("白班与夜班交接要点要写清", paras) == 1
    assert comments.anchor("整体偏长", paras) is None


def test_list_gathers_three_sources_anchored_to_paragraphs(proj):
    code, c = proj
    items = _items(c, code)
    by = {(i["source"], i["seq"], i["para"]) for i in items}
    assert ("review", 1, 1) in by and ("review", 2, 1) in by          # 第 2 段；引号原文在第 2 段
    assert ("expert", 2, 0) in by                                       # 字面重合：分级标准
    assert ("client", 1, 1) in by and ("client", None, None) in by
    assert not any("规则问题" in i["text"] for i in items)              # 平台规则问题不算意见
    assert all(i["status"] == "open" for i in items)
    assert {i["source"] for i in _items(c, code, seq=2)} == {"review", "expert"}
    first = next(i for i in items if i["source"] == "review" and i["seq"] == 1)
    assert first["para_excerpt"].startswith("夜间值班") and first["source_name"] == "异构评审"


def test_dispose_review_and_expert_records_card_and_f4(proj):
    code, c = proj
    items = _items(c, code)
    rv = next(i for i in items if i["source"] == "review" and i["seq"] == 1)
    ex = next(i for i in items if i["source"] == "expert")
    url = f"{_base(code)}/comments"
    assert c.post(f"{url}/{rv['key']}", json={"decision": "decline"}).status_code == 422     # 不采纳要理由
    assert c.post(f"{url}/{rv['key']}", json={"decision": "maybe"}).status_code == 422
    r = c.post(f"{url}/{rv['key']}", json={"decision": "decline", "reason": "时限已在附录统一给出，驳回理由"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "declined"
    assert c.post(f"{url}/{rv['key']}", json={"decision": "adopt"}).status_code == 409
    assert c.post(f"{url}/{ex['key']}", json={"decision": "adopt"}).json()["status"] == "adopted"
    assert c.post(f"{url}/R999-0", json={"decision": "adopt"}).status_code == 404
    after = {i["key"]: i for i in _items(c, code)}
    assert after[rv["key"]]["status"] == "declined" and after[rv["key"]]["reason"].startswith("时限")
    assert after[ex["key"]]["status"] == "adopted"
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.code == code))
        feats = list(db.scalars(select(RevisionFeature).where(RevisionFeature.project_id == pid,
                                                              RevisionFeature.source == "comment")))
        assert sorted((f.section_key, f.kind) for f in feats) == [("D4.1", "review_decline"), ("D4.2", "expert_adopt")]
        assert all(len(f.text_hash) == 16 for f in feats)
        cards = list(db.scalars(select(Confirmation).where(Confirmation.project_id == pid,
                                                           Confirmation.kind == comments.PROCESS_KIND)))
        assert len(cards) == 2 and {x.status for x in cards} == {"resolved"}
        logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "deliverable.comment_dispose",
                                                      AuditLog.project_code == code)))
        assert len(logs) == 2 and not any("时限" in str(x.detail) or "驳回理由" in str(x.detail) for x in logs)


def test_dispose_client_resolves_original_card(proj):
    code, c = proj
    cl = [i for i in _items(c, code) if i["source"] == "client"]
    url = f"{_base(code)}/comments"
    assert c.post(f"{url}/{cl[0]['key']}", json={"decision": "decline", "reason": "已在第 3 章写明"}).status_code == 200
    with SessionLocal() as db:
        card = db.get(Confirmation, int(cl[0]["key"][1:]))
        assert card.status == "resolved" and card.choice == "B" and card.resolution == "已在第 3 章写明"
        f = db.scalar(select(RevisionFeature).where(RevisionFeature.project_id == card.project_id,
                                                    RevisionFeature.source == "comment"))
        assert f is not None and f.kind == "client_decline"
    assert c.post(f"{url}/{cl[1]['key']}", json={"decision": "adopt"}).json()["status"] == "adopted"


def test_reason_guard_and_waiver_shows_declined(proj):
    code, c = proj
    blocking = next(i for i in _items(c, code) if i["source"] == "review" and i["seq"] == 2)
    r = c.post(f"{_base(code)}/comments/{blocking['key']}", json={"decision": "decline", "reason": "口令 Abc@12345"})
    assert r.status_code == 422
    with SessionLocal() as db:
        rid, idx = (int(x) for x in blocking["key"][1:].split("-"))
        pid = db.scalar(select(Project.id).where(Project.code == code))
        db.add(ReviewWaiver(project_id=pid, review_id=rid, issue_index=idx, reason="项目经理已驳回", actor="pm"))
        db.commit()
    again = next(i for i in _items(c, code) if i["key"] == blocking["key"])
    assert again["status"] == "declined" and again["reason"] == "项目经理已驳回"


def test_non_member_gets_404(proj):
    code, _ = proj
    with logged_in_client(app, create_user(("consultant",), {})) as other:
        assert other.get(f"{_base(code)}/comments").status_code == 404
        assert other.post(f"{_base(code)}/comments/C1", json={"decision": "adopt"}).status_code == 404


def test_client_partial_adopt_needs_note_and_goes_into_revision(proj):
    """六期 issue 1231（54-v4 MD.cmt）：客户批注逐条采纳 / 部分采纳 / 不采纳；部分采纳须写采纳哪部分，进修订清单。"""
    from app.project import revise
    code, c = proj
    cl = [i for i in _items(c, code) if i["source"] == "client"]
    url = f"{_base(code)}/comments/{cl[0]['key']}"
    r = c.post(url, json={"decision": "partial"})
    assert r.status_code == 422 and "部分采纳" in r.text
    r = c.post(url, json={"decision": "partial", "reason": "只写交接要点，不改班次"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "partial" and r.json()["reason"] == "只写交接要点，不改班次"
    with SessionLocal() as db:
        card = db.get(Confirmation, int(cl[0]["key"][1:]))
        assert card.status == "resolved" and card.choice == confirmations.FEEDBACK_PARTIAL
        p = db.scalar(select(Project).where(Project.code == code))
        d = dsvc.require_deliverable(db, p, "D4")
        assert card.id in [x.id for x in revise.pending_feedback(db, p, d)]
        plan = revise._plan(db, d, True, [card])
        assert any("部分采纳" in t and "只写交接要点" in t for t in plan[1])
        f = db.scalar(select(RevisionFeature).where(RevisionFeature.project_id == card.project_id,
                                                    RevisionFeature.source == "comment"))
        assert f is not None and f.kind == "client_partial"
    # 部分采纳只给客户批注：评审意见只能采纳或不采纳
    rv = [i for i in _items(c, code) if i["source"] == "review"]
    assert c.post(f"{_base(code)}/comments/{rv[0]['key']}", json={"decision": "partial", "reason": "x"}).status_code == 422


def test_client_card_options_include_partial():
    assert [o["key"] for o in confirmations.FEEDBACK_OPTIONS] == ["A", "C", "B"]
    assert any(o["text"].startswith("部分采纳") for o in confirmations.FEEDBACK_OPTIONS)
