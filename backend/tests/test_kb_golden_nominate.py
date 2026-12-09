"""六期 B61：黄金样例自动提名——项目经理第一次登记验收后，已签署终版的交付件逐章提名，与同章已有样例比较（每章 1～3 份），
入选的出“黄金样例认可”卡给知识专家（我的任务）；认可后去标识投料，不认可只记审计；严格档、不同意回流的不提名；
投料箱“推荐为黄金样例”勾选核不到签章降为写法参考。只用虚拟客户与合成数据。"""
import secrets
from datetime import date

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import golden_nominate as gn
from app.main import app
from app.models import (AuditLog, Deliverable, DeliverableSection, KbItem, KbUpload, KbVersion, Project,
                        SectionVersion, SignOff, User)
from app.project import my_tasks as mt
from app.project import retention
from app.services import storage

from .conftest import create_user, logged_in_client

GOOD = "\n".join(["## 一、现状", "- 值班 6 人，三班轮换，交接班有记录。", "- 告警工单按级别分派，高危 15 分钟响应。",
                  "## 二、差距", "1. 夜间缺少二线支撑，升级路径未写明。", "2. 演练每年一次，频次偏低。",
                  "## 三、整改建议", "| 项 | 建议 | 期限 |", "| 值班 | 补夜间二线 | 1 个月 |",
                  "| 演练 | 改为每季度 | 3 个月 |"] + ["说明：本章为差距分析与整改建议，不构成测评结论。" * 3] * 8)
THIN = "现状：值班 6 人。" * 40                                   # 够长但没有结构，分低
SHORT = "现状：值班 6 人。"


def _project(bodies: tuple[str, ...] = (GOOD,), tier: str = "standard", flowback: bool = True,
             signed: bool = True) -> str:
    code = f"BANK-A{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service=f"G{code[-6:]} 运营体系设计", industry="银行", tier=tier,
                    flowback_allowed=flowback, retro_state="skipped")
        d = Deliverable(code="D4", title="差距分析报告", status="signed" if signed else "draft", revision=1)
        p.deliverables = [d]
        db.add(p)
        db.flush()
        for seq, body in enumerate(bodies, 1):
            s = DeliverableSection(deliverable_id=d.id, seq=seq, title="章", current_version=2, created_by="u")
            s.versions = [SectionVersion(version=1, body="初稿", char_count=1, body_sha="x", author="u", agent_code="w"),
                          SectionVersion(version=2, body=body.replace("值班", f"{code} 值班", 1), char_count=1,
                                         body_sha="x", author="u", agent_code="")]
            db.add(s)
        db.flush()
        if signed:
            db.add(SignOff(project_id=p.id, deliverable_id=d.id, action="sign", revision=1,
                           versions={str(i): 2 for i in range(1, len(bodies) + 1)}, actor="pm"))
        db.commit()
    return code


def _product(code: str) -> str:
    return f"G{code[-6:]}"


def _golden(slot: str, body: str, n: int = 1) -> list[str]:
    out = []
    with SessionLocal() as db:
        for _ in range(n):
            item = KbItem(doc_id=f"KB-G{secrets.token_hex(4)}", layer="L3", domain="OPS", product="SOC", doc_type="GLD",
                          stage="通用", knowledge_kind="golden", slot=slot, industries=["银行"])
            db.add(item)
            db.flush()
            v = KbVersion(item_id=item.id, version=1, status="published", title="样例", body=body, source_type="expert")
            db.add(v)
            db.flush()
            item.current_version_id = v.id
            out.append(item.doc_id)
        db.commit()
    return out


def _nominate(code: str) -> dict:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == create_user()[0]))
        return gn.on_accept(db, u, p)


def _cards(code: str) -> list[dict]:
    with SessionLocal() as db:
        return [c for c in gn.cards(db) if c["slot"].startswith(_product(code) + ".")]


def test_score_and_hint_check():
    assert gn.score(GOOD) > gn.score(THIN) > gn.score(SHORT)
    assert 0 <= gn.score("") <= gn.score(GOOD) <= 1
    assert gn.hint_check("……\n甲方（盖章）：\n日期：\n终版 V1.0")[0] == "golden"
    assert gn.hint_check("这是一份终版报告")[0] == "writing_ref"              # 核不到签章
    assert gn.hint_check("客户签字：\n草稿")[0] == "writing_ref"              # 核不到终版
    assert "写法参考" in gn.hint_check("")[1]


def test_nominate_selected_when_chapter_not_full_and_short_skipped():
    code = _project((GOOD, SHORT))
    out = _nominate(code)
    assert out == {"chapters": 2, "selected": 1, "dropped": 0, "skipped": 1}
    cards = _cards(code)
    assert [c["slot"] for c in cards] == [f"{_product(code)}.D4.ch1"]
    assert "不足 3 份" in cards[0]["why"] and "body" not in cards[0]
    with SessionLocal() as db:                                           # 审计不记正文
        rows = db.scalars(select(AuditLog).where(AuditLog.action == gn.ACTION, AuditLog.project_code == code)).all()
        assert rows and all("值班" not in (r.detail or "") for r in rows)


def test_full_chapter_compares_with_weakest():
    code = _project((GOOD,))
    slot = f"{_product(code)}.D4.ch1"
    weak = _golden(slot, THIN, 3)
    out = _nominate(code)
    assert out["selected"] == 1
    c = _cards(code)[0]
    assert c["replace"] in weak and "优于本章最弱样例" in c["why"]

    code2 = _project((THIN,))
    _golden(f"{_product(code2)}.D4.ch1", GOOD, 3)
    assert _nominate(code2)["dropped"] == 1 and _cards(code2) == []     # 落选不出卡

    code3 = _project((GOOD, GOOD))                                       # 同章待认可的提名也占名额
    _golden(f"{_product(code3)}.D4.ch1", GOOD, 2)
    out = _nominate(code3)
    assert out["selected"] == 2


def test_not_nominated_for_strict_no_consent_or_unsigned():
    for kw in ({"tier": "strict"}, {"flowback": False}, {"signed": False}):
        code = _project(**kw)
        assert _nominate(code)["selected"] == 0 and _cards(code) == []


def test_acceptance_triggers_once_and_card_in_my_tasks():
    code = _project()
    pm = create_user(projects={code: "manager"})
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == pm[0]))
        retention.accept(db, u, p, date(2026, 12, 1), 12)
        retention.accept(db, u, p, date(2026, 12, 2), 12)              # 更正验收日不重提
    assert len(_cards(code)) == 1
    ex = create_user(roles=("knowledge_expert",))
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == ex[0]))
        ref = _cards(code)[0]["ref_id"]
        tasks = [t for t in mt.collect(db, user) if t.kind == "golden_nominate" and t.ref_id == ref]
        assert len(tasks) == 1 and tasks[0].group == "approve" and tasks[0].action == "去认可"
        assert tasks[0].link == f"/kb/card/golden?ref={ref}"                     # 六期 A156：直达单卡处理页
        assert tasks[0].domain == "knowledge" or tasks[0].know_type == "认可"


@pytest.fixture()
def s3(monkeypatch):
    saved: dict = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, ct="": saved.__setitem__((area, key), data))
    return saved


def test_api_accept_submits_deidentified_and_dismiss(s3):
    code = _project((GOOD, GOOD))
    _nominate(code)
    refs = [c["ref_id"] for c in _cards(code)]
    admin = logged_in_client(app, create_user(roles=("knowledge_admin",)))
    expert = logged_in_client(app, create_user(roles=("knowledge_expert",)))
    body = admin.get("/api/kb/health/golden").json()
    assert {c["ref_id"] for c in body["cards"]} >= set(refs) and body["keep_max"] == 3
    assert admin.post(f"/api/kb/health/golden/{refs[0]}", json={"decision": "accept"}).status_code == 403
    assert expert.post(f"/api/kb/health/golden/{refs[0]}", json={"decision": "maybe"}).status_code == 422
    r = expert.post(f"/api/kb/health/golden/{refs[0]}", json={"decision": "accept"})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        up = db.get(KbUpload, r.json()["upload_id"])
        assert up is not None and up.source_project == "" and up.filename.startswith("黄金样例")   # 不带来源项目
    md = next(v for (area, _), v in s3.items() if area == "knowledge").decode("utf-8")
    assert code not in md and "【客户】 值班" in md and "黄金样例" in md         # 项目代号已换
    assert expert.post(f"/api/kb/health/golden/{refs[0]}", json={"decision": "accept"}).status_code == 404
    assert expert.post(f"/api/kb/health/golden/{refs[1]}", json={"decision": "dismiss"}).status_code == 200
    assert _cards(code) == []
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == gn.DECIDE_ACTION)).all()
        assert all(code not in (r.detail or "") and "值班" not in (r.detail or "") for r in rows)


def test_withdrawn_consent_hides_card_and_blocks_accept():
    code = _project()
    _nominate(code)
    ref = _cards(code)[0]["ref_id"]
    with SessionLocal() as db:
        db.scalar(select(Project).where(Project.code == code)).flowback_allowed = False
        db.commit()
        assert all(c["ref_id"] != ref for c in gn.cards(db))
        u = db.scalar(select(User).where(User.username == create_user(roles=("knowledge_expert",))[0]))
        try:
            gn.decide(db, u, ref, "accept")
            raise AssertionError("应 409")
        except gn.DiscoveryError as e:
            assert e.status == 409
