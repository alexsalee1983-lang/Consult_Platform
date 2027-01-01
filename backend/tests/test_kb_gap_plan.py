"""五期 B45：公司知识缺口分流与行动计划——按资料类型分流、按即将开工项目倒推优先级、萃取题与征集卡派给
做过同类项目的人、3 个工作日提醒 / 7 天升级知识管理员、不阻塞交付。只用虚拟项目与虚拟条目。"""
import secrets
from datetime import date, datetime, timedelta, timezone

import yaml
from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import gap_plan, gap_pool
from app.main import app
from app.models import KbGap, Project, ProjectConfig
from app.project import my_tasks

from .conftest import create_user, logged_in_client

PRODUCT = "ZB45"
TODAY = date(2026, 12, 1)                      # 周二


def _project(week: int, members: dict[str, str] | None = None, product: str = PRODUCT, **kw) -> str:
    code = f"GAP-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="虚拟服务", industry="银行", week=week, **kw)
        db.add(p)
        db.flush()
        db.add(ProjectConfig(project_id=p.id, product=product, modules=[], product_version="t", module_versions={},
                             snapshot={}, created_by="t"))
        db.commit()
    return code


def _evalset(tmp_path, keys: list[str]):
    p = tmp_path / "zb45.yaml"
    p.write_text(yaml.safe_dump({"product": PRODUCT, "chapters": [
        {"id": "Z-1", "step": "facts", "title": "现状", "expect": keys[:3]},
        {"id": "Z-2", "step": "design_doc", "title": "设计", "expect": keys[3:]}]}), encoding="utf-8")
    return [p]


def _gap(db, key: str) -> KbGap:
    return db.scalar(select(KbGap).where(KbGap.gap_key == key))


def test_route_priority_assign_remind(tmp_path):
    tag = secrets.token_hex(3)
    keys = [f"b45-{tag}-{k}" for k in ("law", "tpl", "case", "practice", "nosrc", "unused")]
    vet, other = create_user(("consultant",))[0], create_user(("consultant",))[0]
    _project(week=1)                                             # 在做：第 1 周
    done = _project(week=12, accepted_on=TODAY - timedelta(days=30))   # 做过同类项目的人从这里来
    create_user(("consultant",), {done: "member"}, username=f"vet_{tag}")
    vet = f"vet_{tag}"
    with SessionLocal() as db:
        for k, need, plan in zip(keys[:5], ("法规", "条目", "样例", "条目", "标准"), ("", "", "", "", gap_pool.UNAVAILABLE),
                                 strict=True):
            db.add(KbGap(gap_key=k, need=need, plan=plan, status="open"))
        db.commit()
    now = datetime(2026, 12, 1, 2, tzinfo=timezone.utc)
    with SessionLocal() as db:
        from app.models import KbItem
        db.add(KbItem(doc_id=f"L2-TST-B45-TPL-{tag}", layer="L2", domain="TST", product="B45", doc_type="TPL",
                      stage="通用", import_key=keys[1]))
        db.commit()
        out = gap_plan.route(db, TODAY, paths=_evalset(tmp_path, keys), now=now)
        assert out["routed"] >= 5
        routes = {k: _gap(db, k).route for k in keys[:5]}
        assert routes == {keys[0]: "collect", keys[1]: "draft", keys[2]: "solicit", keys[3]: "extract",
                          keys[4]: "project"}
        law, practice = _gap(db, keys[0]), _gap(db, keys[3])
        assert law.need_by == TODAY and law.demand == 1          # 第 1 章现状：在做的项目已经要用
        assert practice.need_by == TODAY + timedelta(weeks=5)    # 设计章：第 6 周，倒推 5 周
        assert practice.assignee == vet and _gap(db, keys[2]).assignee == vet   # 派给做过同类项目的人
        assert law.assignee == "" and _gap(db, keys[1]).assignee == ""
    # 我的任务：萃取题、征集卡，去投料箱
    with SessionLocal() as db:
        from app.models import User
        u = db.scalar(select(User).where(User.username == vet))
        mine = [t for t in my_tasks.collect(db, u) if t.kind == "kb_gap"]
        assert {t.title.split("：")[0] for t in mine} >= {"萃取题", "征集卡"}
        assert all(t.link.startswith("/kb/intake") for t in mine)
    # 3 个工作日提醒，7 天升级知识管理员
    with SessionLocal() as db:
        gap_plan.remind(db, now + timedelta(days=3))                # 周五：3 个工作日
        assert _gap(db, keys[3]).remind_stage == 1
        gap_plan.remind(db, now + timedelta(days=7))
        assert _gap(db, keys[3]).remind_stage == 2
        admin = db.scalar(select(User).where(User.username == create_user(("knowledge_admin",))[0]))
        esc = [t for t in my_tasks.collect(db, admin) if t.kind == "kb_gap"]
        assert any(keys[3] in t.title and "已升级" in t.title for t in esc)
    del other


def test_pass_to_someone_else_and_isolation(tmp_path, monkeypatch):
    tag = secrets.token_hex(3)
    key = f"b45-{tag}-p"
    done = _project(week=12, accepted_on=TODAY)
    a = create_user(("consultant",), {done: "member"}, username=f"a_{tag}")
    b = create_user(("consultant",), {done: "member"}, username=f"b_{tag}")
    with SessionLocal() as db:
        db.add(KbGap(gap_key=key, need="条目", status="open"))
        db.commit()
        paths = _evalset(tmp_path, [f"x-{tag}-1", f"x-{tag}-2", key, f"x-{tag}-3", f"x-{tag}-4", f"x-{tag}-5"])
        monkeypatch.setattr(gap_plan.assembly_eval, "evalset_paths", lambda: paths)
        gap_plan.route(db, TODAY, paths=paths)
        first = _gap(db, key)
        gid, owner = first.id, first.assignee
    assert owner in (a[0], b[0])
    nobody = logged_in_client(app, create_user(("consultant",)))
    try:
        assert nobody.post(f"/api/kb/gaps/{gid}/pass").status_code == 404      # 不是派给他的看不到
    finally:
        nobody.__exit__(None, None, None)
    c = logged_in_client(app, a if owner == a[0] else b)
    try:
        r = c.post(f"/api/kb/gaps/{gid}/pass")
        assert r.status_code == 200, r.text
    finally:
        c.__exit__(None, None, None)
    with SessionLocal() as db:
        g = _gap(db, key)
        assert g.assignee not in ("", owner) and owner in (g.passed or []) and g.remind_stage == 0


def test_route_orders_by_unified_urgency(tmp_path, monkeypatch):
    """六期 v3.3 第 3 波：对账缺口按统一紧迫度（排序值）派题——每人最多 MAX_OPEN 张，排序值低的留到下次；
    方法槽位分流到认可卡（Agent 起草），实践槽位出萃取题；我的任务按排序值从高到低。"""
    from app.kb import reconcile

    tag = secrets.token_hex(3)
    prod = f"ZU{tag}".upper()
    done = _project(week=12, accepted_on=TODAY - timedelta(days=30), product=prod)
    vet = f"vu_{tag}"
    create_user(("consultant",), {done: "member"}, username=vet)
    keys = [reconcile.slot_key(prod, f"{tag}-{i}") for i in range(5)]
    sorts = [2.0, 9.0, 4.0, 16.0, 30.0]
    layers = ["实践", "实践", "实践", "实践", "方法"]
    rec = [{"key": k, "layer": la, "products": [prod], "sort": s}
           for k, la, s in zip(keys, layers, sorts, strict=True)]
    monkeypatch.setattr(reconcile, "gap_list", lambda db, base=None: (rec, set(keys)))
    with SessionLocal() as db:
        for k, la in zip(keys, layers, strict=True):
            db.add(KbGap(gap_key=k, need=la, status="open"))
        db.commit()
        gap_plan.route(db, TODAY, paths=_evalset(tmp_path, []))
        got = {k: _gap(db, k) for k in keys}
        assert got[keys[4]].route == "draft" and got[keys[4]].assignee == ""
        assert {k: g.route for k, g in got.items() if k != keys[4]} == {k: "extract" for k in keys[:4]}
        assert [got[k].assignee == vet for k in keys[:4]] == [False, True, True, True]   # 排序值 2 的留到下次
        assert got[keys[3]].score == 16.0 and got[keys[3]].demand == 0   # B78：排序值不带项目需求
        from app.models import User
        u = db.scalar(select(User).where(User.username == vet))
        mine = [r["title"] for r in gap_plan.tasks(db, u, set())]
        assert [t.split("：", 1)[1] for t in mine] == [keys[3], keys[1], keys[2]]
    assert gap_plan._key_products(keys[0]) == {prod}


def test_assign_sql_count_flat_in_gap_count():
    """#2558：_assign 的 SQL 条数不随缺口数增长（_products 只查一次、_veterans 按产品集合缓存）。"""
    from sqlalchemy import event

    def run(n: int) -> int:
        tag = secrets.token_hex(3)
        gaps = [KbGap(id=10_000_000 + i, gap_key=f"sql-{tag}-{i}", need="条目", status="open", route="extract",
                      assignee="", demand=0) for i in range(n)]
        products = {g.gap_key: {f"NOPROD{i % 2}"} for i, g in enumerate(gaps)}
        with SessionLocal() as db:
            bind = db.get_bind()
            seen: list[str] = []

            def hook(conn, cursor, statement, *a):
                seen.append(statement)
            event.listen(bind, "before_cursor_execute", hook)
            try:
                gap_plan._assign(db, gaps, products, datetime(2026, 12, 1, tzinfo=timezone.utc))
            finally:
                event.remove(bind, "before_cursor_execute", hook)
        return len(seen)

    assert run(12) == run(2)
