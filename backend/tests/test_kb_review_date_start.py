"""复审日从入库日起算（#870）：生效日只作展示，生效多年的现行法规入库不被判“过时”；已入库的自动算的复审日重算。"""
from datetime import date, datetime, timezone

from app.core.db import SessionLocal
from app.kb import meta, review
from app.kb.items import ItemMeta, VersionContent, create_item
from app.models import KbItem

TEN_YEARS_AGO = date(date.today().year - 10, 6, 1)


def _src(**kw) -> VersionContent:
    base = {"title": "网络安全法（虚拟测试）", "body": "第一条 为了保障网络安全。", "source_type": "public",
            "ref_document": "网络安全法", "ref_version": "2016", "ref_status": "current",
            "effective_date": TEN_YEARS_AGO}
    return VersionContent(**{**base, **kw})


def _meta() -> ItemMeta:
    return ItemMeta(layer="L4", domain="CMP", product="GEN", doc_type="SRC", stage="通用",
                    capabilities=["管理"], industries=["通用"])


def test_old_law_ingested_today_is_not_due():
    with SessionLocal() as db:
        v = create_item(db, _meta(), _src(), created_by="expert1")
        assert v.effective_date == TEN_YEARS_AGO                       # 生效日照旧展示
        assert v.review_date == meta.default_review_date("L4", date.today(), "SRC")
        assert v.review_date > date.today()


def test_future_effective_starts_from_effective():
    later = date(date.today().year + 1, 1, 1)
    with SessionLocal() as db:
        v = create_item(db, _meta(), _src(effective_date=later, ref_status="upcoming"), created_by="expert1")
        assert v.review_date == meta.default_review_date("L4", later, "SRC")


def test_rebase_recomputes_auto_dates_only():
    with SessionLocal() as db:
        auto = create_item(db, _meta(), _src(title="老法规甲"), created_by="expert1")
        manual = create_item(db, _meta(), _src(title="老法规乙"), created_by="expert1")
        pub = datetime(date.today().year, 1, 15, tzinfo=timezone.utc)
        for v in (auto, manual):
            v.status, v.published_at = "published", pub
            db.get(KbItem, v.item_id).current_version_id = v.id
        auto.review_date = meta.default_review_date("L4", TEN_YEARS_AGO, "SRC")     # 旧口径算出的，已过
        manual.review_date = date(2020, 1, 1)                                        # 人工填的，不动
        db.commit()
        fixed = review.rebase_review_dates(db)
        assert fixed == [auto.id]
        db.refresh(auto)
        db.refresh(manual)
        assert auto.review_date == meta.default_review_date("L4", pub.date(), "SRC")
        assert manual.review_date == date(2020, 1, 1)
        assert review.rebase_review_dates(db) == []                                  # 再跑不重复改
