"""#2347（12-29 诊断处置第 3 条，拍板 1 = B）：抽检不通过集中在少数批次时，按批次撤回该批，不再整类暂停；
不集中时照旧整类暂停，暂停卡写明“不集中”交负责人重议。阈值不放宽。只用虚拟条目；不调外部模型。"""
import json
import secrets

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import autopublish, candidate
from app.models import AuditLog, KbAlarm, KbItem, KbVersion

BODY = "## 要求\n\n日志留存不少于六个月（虚拟示范）。"


def _rows(kind: str, states: list[str], batch: str = "", status: str = "published") -> list[int]:
    """按顺序建自动发布、已抽检的版本（新的在后），返回版本编号。"""
    ids: list[int] = []
    with SessionLocal() as db:
        for s in states:
            item = KbItem(doc_id=f"KB-P77{secrets.token_hex(4)}", layer="L1", domain="OPS", product="SOC",
                          doc_type="REG", stage="通用")
            db.add(item)
            db.flush()
            v = KbVersion(item_id=item.id, version=1, status=status, title="日志留存（虚拟）", body=BODY,
                          source_type="public", deid_status="not_needed", auto_review=kind, sample_state=s,
                          batch_key=batch)
            db.add(v)
            db.flush()
            if status == "published":
                item.current_version_id = v.id
            ids.append(v.id)
        db.commit()
    return ids


def _clear() -> None:
    with SessionLocal() as db:
        for a in db.scalars(select(KbAlarm).where(KbAlarm.kind.in_(
                [*autopublish.PAUSE_CARDS.values(), *autopublish.RESUME_CARDS.values()]))):
            db.delete(a)
        db.commit()


def _open(db, kind: str) -> list[KbAlarm]:
    return list(db.scalars(select(KbAlarm).where(KbAlarm.status == "open", KbAlarm.kind == kind)))


def test_concentrated_failures_withdraw_batch_instead_of_pause() -> None:
    _clear()
    kind = autopublish.PLATFORM
    bad = f"G-bad{secrets.token_hex(3)}"
    _rows(kind, ["passed"] * 20)                                           # 垫底：撤回后窗口补进来的旧样本
    _rows(kind, ["passed"] * 16, batch=f"G-ok{secrets.token_hex(3)}")
    bad_ids = _rows(kind, ["failed", "passed", "failed", "failed"], batch=bad)
    shadow = _rows(kind, [""], batch=bad, status=candidate.STATUS)          # 同批还在候选观察期的也退回
    with SessionLocal() as db:
        before = autopublish.sample_stats(db, kind)
        assert before["checked"] == 20 and before["failed"] == 3 and before["suspended"]
        assert autopublish.watch_pause(db, kind) == "withdrawn"
        assert not _open(db, autopublish.PAUSE_CARDS[kind])                 # 不整类暂停
        assert autopublish.suspended(db, kind) == ""
        after = autopublish.sample_stats(db, kind)
        assert after["checked"] == 20 and after["failed"] == 0
        for vid in [*bad_ids, *shadow]:
            v = db.get(KbVersion, vid)
            assert v.status == "in_review" and v.candidate_result == "rolled_back"
            assert v.item.current_version_id != vid                         # 检索不再查到
        a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.autopublish_batch_withdraw")
                       .order_by(AuditLog.id.desc())).first()
        d = json.loads(a.detail)
        assert d["kind"] == kind and d["batch"] == bad and d["withdrawn"] == 5 and d["failed"] == 3
        assert "日志留存" not in a.detail                                   # 审计不记正文


def test_spread_failures_still_pause_and_card_says_not_concentrated() -> None:
    _clear()
    kind = autopublish.PLATFORM
    _rows(kind, ["passed"] * 20)
    for _ in range(4):                                                      # 4 个批次各 1 条不通过：不集中
        _rows(kind, ["passed", "passed", "passed", "passed", "failed"], batch=f"G-sp{secrets.token_hex(3)}")
    with SessionLocal() as db:
        assert autopublish.watch_pause(db, kind) == "paused"
        [card] = _open(db, autopublish.PAUSE_CARDS[kind])
        assert card.counts["concentrated"] is False
        assert len(card.counts["batches"]) == 4 and all(b["failed"] == 1 for b in card.counts["batches"])
        assert db.scalar(select(KbVersion.id).where(KbVersion.candidate_result == "rolled_back",
                                                    KbVersion.batch_key.like("G-sp%"))) is None
    _clear()


def test_unbatched_failures_pause_as_before_and_switch_off(monkeypatch) -> None:
    _clear()
    kind = autopublish.PLATFORM
    _rows(kind, ["passed"] * 17 + ["failed"] * 3)                           # 未分批的不能按批撤回
    with SessionLocal() as db:
        assert autopublish.watch_pause(db, kind) == "paused"
    _clear()
    _rows(kind, ["passed"] * 20)
    bad = f"G-off{secrets.token_hex(3)}"
    _rows(kind, ["failed"] * 3, batch=bad)
    monkeypatch.setattr(get_settings(), "kb_sample_batch_withdraw", False)  # 关掉开关回到整类暂停
    with SessionLocal() as db:
        assert autopublish.watch_pause(db, kind) == "paused"
        assert db.scalar(select(KbVersion.id).where(KbVersion.batch_key == bad,
                                                    KbVersion.candidate_result == "rolled_back")) is None
    _clear()
