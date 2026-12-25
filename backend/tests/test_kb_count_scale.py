"""六期 #2191（总成 6.0 第 7 条“写入时更新的计数表，不在读取时现算”）规模评估的守护测试。

评估结论（PR 描述与 docs/模块约定.md 知识库约定）：知识全景与健康总览按现行条目一次读齐后在内存里汇总，
SQL 条数与条目数无关；试用机量级（约 300 条）在 perf-budget job 里 P95 ≤100ms，暂不加计数表。
这里锁住“SQL 条数不随条目数增长”：一旦变成逐条查询（规模上去就会慢），本用例失败，再按 6.0 第 7 条上计数表。
"""
from sqlalchemy import delete, func, select

from app.core.db import SessionLocal
from app.main import app
from app.models import KbChunk, KbItem, KbVersion

from .conftest import create_user, logged_in_client

PATHS = ("/api/kb/panorama", "/api/kb/panorama?view=product&product=SOC", "/api/kb/health/overview")


def _seed(n: int, start: int) -> None:
    with SessionLocal() as db:
        for k in range(start, start + n):
            it = KbItem(doc_id=f"L1-GOV-SOC-STD-C{k:05d}", layer="L1", domain="GOV", product="SOC", doc_type="SRC",
                        stage="S3", classification="internal", owner="scale", control_ids=["GOV.01.01.01"],
                        industries=["银行"])
            db.add(it)
            db.flush()
            v = KbVersion(item_id=it.id, version=1, title=f"规模条目 {k}", body="正文", status="published",
                          source_type="public", ref_document="GB/T 22239-2019", created_by="scale")
            db.add(v)
            db.flush()
            it.current_version_id = v.id
            db.add(KbChunk(version_id=v.id, seq=0, heading="一", text="切片"))
        db.commit()


def _counts(c, count_sql) -> dict[str, int]:
    out = {}
    for p in PATHS:
        assert c.get(p).status_code == 200   # 预热（配置、规则按指纹缓存）
        with count_sql() as stmts:
            r = c.get(p)
        assert r.status_code == 200, r.text[:200]
        out[p] = len(stmts)
    return out


def test_panorama_and_health_sql_flat_in_item_count(count_sql):
    lead = create_user(("project_lead", "knowledge_admin", "knowledge_expert"))
    try:
        _seed(5, 0)
        with logged_in_client(app, lead) as c:
            small = _counts(c, count_sql)
            _seed(60, 100)
            with SessionLocal() as db:
                assert db.scalar(select(func.count()).select_from(KbItem).where(KbItem.owner == "scale")) == 65
            big = _counts(c, count_sql)
        assert big == small, {"5 条": small, "65 条": big}
    finally:   # 共享测试库：造的条目删掉，不影响别的用例看到的全景计数
        with SessionLocal() as db:
            ids = select(KbItem.id).where(KbItem.owner == "scale")
            vids = select(KbVersion.id).where(KbVersion.item_id.in_(ids))
            db.execute(delete(KbChunk).where(KbChunk.version_id.in_(vids)))
            db.query(KbItem).filter(KbItem.owner == "scale").update({KbItem.current_version_id: None})
            db.execute(delete(KbVersion).where(KbVersion.item_id.in_(ids)))
            db.execute(delete(KbItem).where(KbItem.owner == "scale"))
            db.commit()
