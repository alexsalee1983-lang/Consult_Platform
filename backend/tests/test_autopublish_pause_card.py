"""issue 1976（总成 6.5 第 8 步，走查 B7）：自动发布按抽检暂停时给知识管理员出例外卡，达标自动恢复并出通知卡。
只用虚拟条目；不调外部模型。"""
import json
import secrets
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import autopublish, gap_loop
from app.models import AuditLog, KbAlarm, KbItem, KbReview, KbVersion

BODY = "## 要求\n\n日志留存不少于六个月（虚拟示范）。"


def _window(kind: str, states: list[str], note: str = "") -> list[str]:
    """按顺序建一批自动发布、已抽检的现行版本（新的在后），返回条目编号。"""
    ids: list[str] = []
    with SessionLocal() as db:
        for s in states:
            item = KbItem(doc_id=f"KB-P76{secrets.token_hex(4)}", layer="L1", domain="OPS", product="SOC",
                          doc_type="REG", stage="通用")
            db.add(item)
            db.flush()
            v = KbVersion(item_id=item.id, version=1, status="published", title="日志留存（虚拟）", body=BODY,
                          source_type="public", deid_status="not_needed", auto_review=kind, sample_state=s)
            db.add(v)
            db.flush()
            item.current_version_id = v.id
            if note:
                db.add(KbReview(version_id=v.id, reviewer="agent:kb_review", review_role="sample_agent",
                                decision="reject" if s == "failed" else "approve", comment="Agent 抽检",
                                findings={"verdict": s, "note": note if s == "failed" else ""}))
            ids.append(item.doc_id)
        db.commit()
    return ids


def _open(db, kind: str) -> list[KbAlarm]:
    return list(db.scalars(select(KbAlarm).where(KbAlarm.status == "open", KbAlarm.kind == kind)))


def _clear() -> None:
    with SessionLocal() as db:
        for a in db.scalars(select(KbAlarm).where(KbAlarm.kind.in_(
                [*autopublish.PAUSE_CARDS.values(), *autopublish.RESUME_CARDS.values()]))):
            db.delete(a)
        db.commit()


def test_pause_opens_one_card_with_samples_and_agent_summary_no_body() -> None:
    _clear()
    kind = autopublish.PLATFORM
    ids = _window(kind, ["passed"] * 17 + ["failed"] * 3, note="条号与原件不一致")
    with SessionLocal() as db:
        assert autopublish.watch_pause(db, kind) == "paused"
        [card] = _open(db, autopublish.PAUSE_CARDS[kind])
        c = card.counts
        assert c["checked"] == 20 and c["failed"] == 3 and c["fail_max"] == 0.10
        assert [s["doc_id"] for s in c["samples"]] == list(reversed(ids))          # 近 20 条，新的在前
        assert {s["state"] for s in c["samples"]} == {"passed", "failed"}
        assert c["agent"]["failed"] == 3 and c["agent"]["passed"] == 17
        assert c["agent"]["notes"] == ["条号与原件不一致"] * 3
        assert "日志留存" not in json.dumps(c, ensure_ascii=False)                  # 卡里不放正文
        a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.autopublish_pause")
                       .order_by(AuditLog.id.desc())).first()
        d = json.loads(a.detail)
        assert d["kind"] == kind and d["checked"] == 20 and d["failed"] == 3
        assert "条号与原件不一致" not in a.detail and "日志留存" not in a.detail   # 审计只记计数与类别
        # 重复暂停（又判一次、又多一条不通过）不重复出卡，只更新这张卡
        assert autopublish.watch_pause(db, kind) == ""
    _window(kind, ["failed"])
    with SessionLocal() as db:
        assert autopublish.watch_pause(db, kind) == ""
        [card] = _open(db, autopublish.PAUSE_CARDS[kind])
        assert card.counts["failed"] == 4
        assert gap_loop.alarms(db)[0]["label"].startswith("自动发布暂停")


def test_back_within_limit_resumes_and_notifies_admin() -> None:
    _clear()
    kind = autopublish.AGENT
    _window(kind, ["failed"] * 3 + ["passed"] * 17)
    with SessionLocal() as db:
        assert autopublish.watch_pause(db, kind) == "paused"
        assert "抽检" in autopublish.suspended(db, kind)
    _window(kind, ["passed"] * 2)                                                  # 新样本挤出旧失败：窗口 1/20
    with SessionLocal() as db:
        assert autopublish.suspended(db, kind) == ""
        assert autopublish.watch_pause(db, kind) == "resumed"
        assert _open(db, autopublish.PAUSE_CARDS[kind]) == []
        closed = db.scalars(select(KbAlarm).where(KbAlarm.kind == autopublish.PAUSE_CARDS[kind])).one()
        assert closed.resolved_by == "platform"
        [note] = _open(db, autopublish.RESUME_CARDS[kind])                        # 通知卡：知识管理员点“已处理”关
        assert note.counts["checked"] == 20 and note.counts["failed"] == 1
        assert autopublish.watch_pause(db, kind) == ""                            # 不重复通知
        assert len(_open(db, autopublish.RESUME_CARDS[kind])) == 1
        assert db.scalar(select(AuditLog.id).where(AuditLog.action == "kb.autopublish_resume")) is not None


def test_sample_check_drives_pause_card() -> None:
    """人工抽检判不通过使窗口超限时，当场出卡（不等下一批）。"""
    from .conftest import create_user
    from app.models import User

    _clear()
    kind = autopublish.PLATFORM
    _window(kind, ["passed"] * 17 + ["failed"] * 2)
    name, *_ = create_user(("knowledge_expert",))
    with SessionLocal() as db:
        item = KbItem(doc_id=f"KB-P76{secrets.token_hex(4)}", layer="L1", domain="OPS", product="SOC",
                      doc_type="REG", stage="通用")
        db.add(item)
        db.flush()
        v = KbVersion(item_id=item.id, version=1, status="published", title="日志留存（虚拟）", body=BODY,
                      source_type="public", deid_status="not_needed", auto_review=kind, sample_state="pending",
                      created_by="kb-import", submitted_by="kb-import")
        db.add(v)
        db.flush()
        item.current_version_id = v.id
        db.commit()
        user = db.scalar(select(User).where(User.username == name))
        autopublish.sample_check(db, user, v, "fail", "条号与原件不一致")
        assert len(_open(db, autopublish.PAUSE_CARDS[kind])) == 1


def test_intake_ok_does_not_close_pause_card() -> None:
    """正常入库只关入库报警（入库数为 0、正文率低），不关自动发布暂停卡。"""
    _clear()
    kind = autopublish.PLATFORM
    _window(kind, ["failed"] * 3 + ["passed"] * 17)
    _window(kind, ["failed"] * 3)
    with SessionLocal() as db:
        autopublish.watch_pause(db, kind)
        assert len(_open(db, autopublish.PAUSE_CARDS[kind])) == 1
        ok = SimpleNamespace(count=2, listing=[], body=2)
        assert gap_loop.check_intake(db, Path("G-ok"), ok, 2) is None
        assert len(_open(db, autopublish.PAUSE_CARDS[kind])) == 1
