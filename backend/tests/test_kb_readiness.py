"""条目状态与专家指标（三期 F2② 残留；v3.3 第 4 波起章节就绪度已下线，只有 B70 对账一个口径）。"""
from collections.abc import Iterator
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.kb import readiness as rd
from app.models import KbItem, KbReview, KbVersion


PREFIX = "rd-"


def _item(db, key: str, doc_type: str = "MTD", layer: str = "L2", status: str | None = "published",
          retired: bool = False, recheck: str = "", reviews: list[dict] | None = None) -> KbItem:
    n = db.scalar(select(KbItem.id).order_by(KbItem.id.desc())) or 0
    item = KbItem(doc_id=f"{layer}-TST-RDX-{doc_type}-{900000 + n + 1}", layer=layer, domain="TST", product="RDX",
                  doc_type=doc_type, stage="通用", import_key=PREFIX + key, retired=retired)
    db.add(item)
    db.flush()
    if status:
        v = KbVersion(item_id=item.id, version=1, status=status, title="虚拟条目", body="正文", source_type="expert",
                      recheck_state=recheck)
        db.add(v)
        db.flush()
        if status == "published":
            item.current_version_id = v.id
        for r in reviews or []:
            db.add(KbReview(version_id=v.id, reviewer="rd_expert", review_role=r.get("role", "content"),
                            decision=r["decision"], findings=r.get("findings", {}),
                            created_at=r.get("at", utcnow() - timedelta(days=1))))
    db.commit()
    return item


@pytest.fixture(scope="module")
def keys() -> Iterator[dict[str, str]]:
    with SessionLocal() as db:
        _item(db, "ok-1")
        _item(db, "cand", status="in_review")
        _item(db, "recheck", recheck="pending")
        _item(db, "gone", retired=True)
    yield {k: PREFIX + k for k in ("ok-1", "cand", "recheck", "gone", "nothing")}
    with SessionLocal() as db:
        for item in db.scalars(select(KbItem).where(KbItem.import_key.like(f"{PREFIX}%"))):
            item.retired = True
        db.commit()


def test_slot_states(keys):
    with SessionLocal() as db:
        st = rd._slot_states(db, set(keys.values()))
    assert {k: st[v]["state"] for k, v in keys.items()} == {
        "ok-1": "ready", "cand": "candidate", "recheck": "recheck", "gone": "retired", "nothing": "missing"}
    assert st[keys["ok-1"]]["doc_type"] == "MTD" and st[keys["nothing"]]["doc_type"] == ""
    assert st[keys["ok-1"]]["wait"] == "" and st[keys["cand"]]["wait"] == "expert"
    assert "tier" not in st[keys["ok-1"]] and "weight" not in st[keys["ok-1"]]     # 旧就绪度加权已下线


def test_old_matrix_retired():
    assert not hasattr(rd, "matrix") and not hasattr(rd, "GRADE_WEIGHT")


def test_paths_from_dir_and_default(tmp_path, monkeypatch):
    (tmp_path / "a.yaml").write_text("x: 1", encoding="utf-8")
    (tmp_path / "b.txt").write_text("x", encoding="utf-8")
    monkeypatch.setenv("KB_READINESS_EVALSETS", str(tmp_path))
    from app.core.config import get_settings
    get_settings.cache_clear()
    try:
        assert rd.evalset_paths() == [tmp_path / "a.yaml"]
        monkeypatch.setenv("KB_READINESS_EVALSETS", "")
        get_settings.cache_clear()
        assert [p.name for p in rd.evalset_paths()] == ["assembly_samples.yaml"]     # 默认用平台回归样例
    finally:
        get_settings.cache_clear()


def _expert_rows(db, doc_type: str, n: int, edited: int, minutes: float | None, rejects: int = 0,
                 days_ago: int = 1) -> None:
    for i in range(n + rejects):
        approve = i < n
        f = {}
        if approve and minutes is not None:
            f = {"minutes": minutes, "edited": i < edited}
        _item(db, f"{doc_type}-{days_ago}-{i}", doc_type=doc_type, status="published" if approve else "rejected",
              reviews=[{"decision": "approve" if approve else "reject", "findings": f,
                        "at": utcnow() - timedelta(days=days_ago)},
                       {"role": "agent", "decision": "flag", "at": utcnow() - timedelta(days=days_ago)}])


def test_expert_metrics_by_type_and_low_edit_alert():
    with SessionLocal() as db:
        _expert_rows(db, "ZZA", 20, 0, 3.0, rejects=5)      # 20 条采纳全没改：修改率 0，触发提醒
        _expert_rows(db, "ZZB", 4, 2, 6.0)                 # 条数不够，不提醒
        _expert_rows(db, "ZZC", 3, 0, None)                # 没有耗时与修改记录（B17 前）
        _expert_rows(db, "ZZD", 5, 0, 1.0, days_ago=200)   # 窗外
        end = utcnow()
        rows = {r["doc_type"]: r for r in rd.expert_metrics(db, end - timedelta(days=90), end)["by_type"]}
        alerts = rd.expert_metrics(db, end - timedelta(days=90), end)["alerts"]
    zza = rows["ZZA"]
    assert (zza["reviews"], zza["approved"], zza["adopt_rate"]) == (25, 20, 0.8)
    assert zza["minutes_per_item"] == 3.0 and zza["edit_rate"] == 0.0 and zza["low_edit"] is True
    assert rows["ZZB"]["edit_rate"] == 0.5 and rows["ZZB"]["low_edit"] is False
    assert rows["ZZC"]["minutes_per_item"] is None and rows["ZZC"]["edit_rate"] is None
    assert "ZZD" not in rows
    mine = [a for a in alerts if "ZZ" in a]
    assert len(mine) == 1 and "ZZA" in mine[0] and "抽查" in mine[0]
