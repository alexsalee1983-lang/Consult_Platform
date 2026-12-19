"""六期 A251 续（#1652）：页面主接口 P95 的进程级与请求级优化。

- 启动后冻结 GC：长寿对象（模块、配置缓存）移到永久代，第 2 代回收不再每次扫全堆（实测 P95 尖刺 170～270ms 全是第 2 代回收）；
- 需求槽位、对账规则按配置文件指纹复用，不在逐项目调用里重复解析；
- 指标与自动化账本逐项目取产品代号改为一次取齐。
"""
import gc

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import reconcile
from app.main import app
from app.core.permissions import PROJECT_LEAD
from app.models import Project, User
from app.project import configs
from app.services import indicators_v4, rule_set

from .conftest import create_user, logged_in_client


def test_gc_frozen_while_running_and_released_on_shutdown():
    gc.unfreeze()
    with TestClient(app):
        assert gc.get_freeze_count() > 0
    assert gc.get_freeze_count() == 0


def test_gc_gen0_threshold_raised_while_running_and_restored_on_shutdown():
    """#1719：运行中第 0 代阈值调大（请求内的临时对象多半由引用计数当场释放，不再被反复晋升到第 2 代，
    组合视图 P95 尖刺来自第 2 代回收，每次 70～80ms）；退出时恢复原阈值。"""
    from app import main

    saved = gc.get_threshold()
    gc.set_threshold(700, *saved[1:])  # 同进程别的测试可能留下未退出的 lifespan，先定一个已知起点
    try:
        old = gc.get_threshold()
        with TestClient(app):
            assert gc.get_threshold()[0] == main.GC_GEN0_THRESHOLD > old[0]
        assert gc.get_threshold() == old
    finally:
        gc.set_threshold(*saved)


def test_demands_reused_while_catalog_unchanged():
    assert reconcile.demands() is reconcile.demands()


def test_rules_reused_and_follow_overlay(monkeypatch):
    a = reconcile.load_rules()
    assert reconcile.load_rules() is a
    monkeypatch.setattr(rule_set, "_bumps", rule_set._bumps + 1)
    b = reconcile.load_rules()
    assert b is not a and b.version != a.version


def test_product_of_one_query_per_session(count_sql):
    with SessionLocal() as db:
        ps = list(db.query(Project).limit(5))
        with count_sql() as stmts:
            got = [indicators_v4._product_of(db, p) for p in ps]
        assert len(stmts) == 1
        assert all(isinstance(x, str) for x in got)


@pytest.mark.parametrize("path", ["/api/portfolio", "/api/projects/health"])
def test_d1_sections_loaded_once(count_sql, path):
    """主计划读 D1 正文：各项目交付件的章节一次取齐，不逐项目懒加载（50 项目种子下组合视图 53 条 → 1 条）。"""
    tag = "PF" if "portfolio" in path else "PH"
    lead = create_user({PROJECT_LEAD}, username=f"a251-{tag.lower()}")  # 小写：PG 排序规则与 Python 对大小写排序不同，会打乱 lookup 排序断言
    with SessionLocal() as db:
        manager = db.scalar(select(User).where(User.username == lead[0]))
        for i in range(3):
            p = configs.create(db, actor=lead[0], code=f"SECT-{tag}{i}", tier="standard", manager=manager,
                               product="SOC", industry="银行")
            assert any(d.code == "D1" for d in p.deliverables)
        db.commit()
    client = logged_in_client(app, lead)
    try:
        assert client.get(path).status_code == 200
        with count_sql() as stmts:
            assert client.get(path).status_code == 200
    finally:
        client.close()
    # 只预取 D1 的章节（plan_source 只读 D1），一条 SQL，不随交付件数分批增长
    assert sum("FROM deliverable_sections" in s for s in stmts) == 1


def test_prefetch_plan_sections_only_d1():
    """组合视图 P95 余量：章节只取 D1 的（全部交付件的章节整行载入约占组合视图四成耗时），别的交付件章节仍按需懒加载。"""
    from sqlalchemy import inspect

    from app.project import stages

    lead = create_user({PROJECT_LEAD}, username="a251_d1only")
    with SessionLocal() as db:
        manager = db.scalar(select(User).where(User.username == lead[0]))
        p = configs.create(db, actor=lead[0], code="SECT-D1ONLY", tier="standard", manager=manager,
                           product="SOC", industry="银行")
        db.commit()
        pid = p.id
    with SessionLocal() as db:
        projects = db.scalars(select(Project).where(Project.id == pid)).all()
        stages.prefetch_plan_sections(db, projects)
        ds = projects[0].deliverables
        assert any(d.code == "D1" for d in ds) and any(d.code != "D1" for d in ds)
        for d in ds:
            assert ("sections" in inspect(d).dict) == (d.code == "D1"), d.code
        d1 = next(d for d in ds if d.code == "D1")
        assert [s.seq for s in d1.sections] == sorted(s.seq for s in d1.sections)


def test_prefetched_snapshot_parsed_once_and_follows_writes(monkeypatch):
    """组合视图三成耗时在逐项目解析配置快照 JSON：快照原文没变就复用上次解析结果，写入（改档位等）后重新解析。"""
    from app.project import depth

    lead = create_user({PROJECT_LEAD}, username="a251-snap")
    with SessionLocal() as db:
        manager = db.scalar(select(User).where(User.username == lead[0]))
        p = configs.create(db, actor=lead[0], code="SNAP-A1", tier="standard", manager=manager,
                           product="SOC", industry="银行")
        db.commit()
        pid = p.id
    with SessionLocal() as db:
        configs.prefetch(db, [pid])
        first = configs.snapshot(db, db.get(Project, pid))
    parsed: list[int] = []
    real = configs._parse
    monkeypatch.setattr(configs, "_parse", lambda raw: parsed.append(1) or real(raw))
    with SessionLocal() as db:
        configs.prefetch(db, [pid])
        assert configs.snapshot(db, db.get(Project, pid)) is first
    assert parsed == []
    with SessionLocal() as db:
        p = db.get(Project, pid)
        depth._save(db, depth._row(db, p), "depth", "deep")
        db.commit()
    with SessionLocal() as db:
        configs.prefetch(db, [pid])
        assert configs.snapshot(db, db.get(Project, pid))["depth"] == "deep"
    assert parsed == [1]


def test_supply_skips_items_without_controls():
    """对账供给只读挂了控制项的条目：没挂控制项（control_ids 为空列表）的不整行读出再丢掉（组合视图每请求一次）。"""
    from datetime import date

    from sqlalchemy import event

    from app.models import KbItem

    with SessionLocal() as db:
        items = [KbItem(doc_id=f"L2-OPS-SOC-TPL-S{i:05d}", layer="L2", domain="OPS", product="SOC", doc_type="TPL",
                        stage="S3", classification="internal", owner="perf", control_ids=ctl)
                 for i, ctl in enumerate(([], [], ["GB-T-22239.8.1.1"]))]
        db.add_all(items)
        db.commit()
        empty_ids = {items[0].id, items[1].id}
        with_ctl_id = items[2].id
        db.expunge_all()
        loaded: list[int] = []

        def on_load(target, _ctx):
            loaded.append(target.id)

        event.listen(KbItem, "load", on_load)
        try:
            reconcile.supply_rows(db, date.today(), reconcile.load_rules())
        finally:
            event.remove(KbItem, "load", on_load)
        # 全量测试库里别的用例留下的条目也会被读到，只核本用例造的三条
        assert not empty_ids & set(loaded), loaded
        assert with_ctl_id in loaded


def test_panorama_rows_one_query_without_body(count_sql):
    """知识全景每请求读一遍现行条目：一条 SQL 取齐，只取列表要的列，不读正文、不逐条懒加载条目（#1652）。"""
    from app.kb import panorama as pn
    from app.models import KbItem, KbVersion

    with SessionLocal() as db:
        it = KbItem(doc_id="L1-GOV-SOC-STD-Q00001", layer="L1", domain="GOV", product="SOC", doc_type="STD", stage="S3",
                    classification="internal", owner="perf", control_ids=["GOV.01.01.01"], industries=["银行"])
        db.add(it)
        db.flush()
        v = KbVersion(item_id=it.id, version=2, title="全景行", body="正文" * 50, status="published", source_type="public",
                      ref_document="GB/T 22239-2019", created_by="perf")
        db.add(v)
        db.flush()
        it.current_version_id = v.id
        db.commit()
        db.expunge_all()
        with count_sql() as stmts:
            rows = pn.load_rows(db)
        row = next(r for r in rows if r.doc_id == "L1-GOV-SOC-STD-Q00001")
        assert len(stmts) == 1, stmts
        assert "body" not in stmts[0].lower()
        assert (row.title, row.version, row.controls, row.industries) == ("全景行", 2, ("GOV.01.01.01",), ("银行",))
        db.expunge_all()
        assert row.level == pn.precedence.tier(db.get(KbVersion, v.id))


def test_rules_file_parsed_once_until_changed(monkeypatch, tmp_path):
    """#1652：“我的任务”每请求读两次任务超时，规则 yaml 不再每次重新解析；文件改了才重读。"""
    from app.kb.reconcile import RULES_FILE
    from app.products import config as product_config

    f = tmp_path / RULES_FILE
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("delivery:\n  task_remind_days: 3\n", encoding="utf-8")
    monkeypatch.setattr(product_config, "catalog_dir", lambda: tmp_path)
    calls = []
    real = rule_set.yaml_load
    monkeypatch.setattr(rule_set, "yaml_load", lambda s: calls.append(1) or real(s))
    a = rule_set._file_raw()
    assert rule_set._file_raw() is a and len(calls) == 1
    f.write_text("delivery:\n  task_remind_days: 55\n", encoding="utf-8")
    assert rule_set._get(rule_set._file_raw(), "delivery.task_remind_days") == 55 and len(calls) == 2


def test_task_payload_decoded_once_and_not_shared():
    """#1652：待办表 payload 同一内容只解析一次；读出的 Task 改了卡内字段不影响下次读出。"""
    import json

    from app.project import my_tasks as mt

    payload = json.dumps([{"kind": "confirm", "ref_id": 1, "title": "t", "link": "/x",
                           "fields": [{"label": "甲", "value": ""}], "due": "2026-12-01", "refs": [1]}])
    a = mt._decode(payload)
    assert mt._decode(payload) is a
    t = mt._load(a[0])
    t.fields[0]["value"] = "改过"
    t.fields.append({"label": "乙", "value": ""})
    again = mt._load(mt._decode(payload)[0])
    assert again.fields == [{"label": "甲", "value": ""}] and again.refs == (1,)


def test_tally_matches_card_count():
    """#1652：summary 的各维度计数一遍数齐，与逐维度 card_count 同口径（拆份同卡只算一张）。"""
    from app.project import my_tasks as mt

    a = mt.Task(kind="kb_content", ref_id=1, title="a", link="/", part=1, layer="today")
    b = mt.Task(kind="kb_content", ref_id=1, title="a", link="/", part=2, layer="today")
    c = mt.Task(kind="confirm", ref_id=2, title="c", link="/", layer="week")
    got = mt._tally([a, b, c])
    for dim, pick in (("all", None), (("kind", "kb_content"), lambda t: t.kind == "kb_content"),
                      (("layer", "week"), lambda t: t.layer == "week"), (("domain", "knowledge"), lambda t: t.domain == "knowledge"),
                      (("group", c.group), lambda t: t.group == c.group)):
        assert len(got[dim]) == mt.card_count([t for t in [a, b, c] if pick is None or pick(t)])
    assert len(got["all"]) == 2
