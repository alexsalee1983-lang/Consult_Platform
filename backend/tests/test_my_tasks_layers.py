"""五期 A84：我的任务统一分层分类与排序（负责人 2026-12-04，《平台整体设计总成》3.2、《知识中心整体架构》8.1、4.3）。

- 第一层按急缓：今天必须（今天到期、阻塞下游或已超时）/ 本周（7 天内到期）/ 可以等。
- 第二层按事情类型：签署与确认 / 审批与认可 / 例外与处置 / 补资料；投毒处置在例外与处置。
- 每张卡带“项目 / 知识”标签；项目卡与知识卡同一个排序值：紧迫度 ÷ 预估工时（工时参数暂不调，沿用 MINUTES）。
- 知识任务只有 5 类（认可、改稿、裁决冲突、补经验、批新来源），卡片固定 5 项：做什么、为什么、初稿、预计耗时、截止。
"""
import secrets
from datetime import date, timedelta

from app.core.db import SessionLocal
from app.main import app
from app.models import Confirmation, Deliverable, Project
from app.project import my_tasks as mt

from .conftest import create_user, logged_in_client

TODAY = date(2026, 12, 4)
W = mt.Weights(impact=1.0, uncertainty=1.0, quota=50)


def _t(kind: str, title: str, impact: float = 0.0, **kw) -> mt.Task:
    return mt.Task(kind=kind, ref_id=hash(title) % 10000, title=title, link="/", impact=impact, **kw)


# ---- 分层、分类、标签 ----

def test_every_kind_has_one_of_four_groups_and_a_domain():
    assert set(mt.GROUPS) == {"sign", "approve", "exception", "material"}
    assert list(mt.GROUPS.values()) == ["签署与确认", "审批与认可", "例外与处置", "补资料"]
    for k in mt.KINDS:
        t = _t(k, k)
        assert t.group in mt.GROUPS, k
        assert t.domain in ("project", "knowledge"), k
    assert _t("poison", "p").group == "exception" and _t("poison", "p").domain == "knowledge"
    assert _t("deliverable_review", "d").group == "sign" and _t("deliverable_review", "d").domain == "project"
    assert _t("kb_content", "k").group == "approve" and _t("deletion", "x").group == "sign"
    assert _t("kb_gap", "g").group == "material" and _t("run_delay", "r").group == "exception"


def test_knowledge_task_types_are_only_the_five():
    assert mt.KNOW_TYPES == ("认可", "改稿", "裁决冲突", "补经验", "批新来源")
    for k in mt.KINDS:
        t = _t(k, k)
        if t.domain == "knowledge" and t.group in ("approve", "material"):
            assert t.know_type in mt.KNOW_TYPES, k
        else:
            assert t.know_type == "", k                   # 项目卡、例外卡不算知识任务五类
    assert _t("source_confirm", "s").know_type == "批新来源"
    assert _t("kb_gap", "g").know_type == "补经验"
    ask = _t("extraction", "q", grp="material", ktype="补经验")
    assert ask.group == "material" and ask.know_type == "补经验"


def test_layer_today_week_wait():
    assert _t("confirmation", "a", urgent=True).layer_on(TODAY) == "today"            # 阻塞下游或已超时
    assert _t("selfeval", "b", due=TODAY).layer_on(TODAY) == "today"                  # 今天到期
    assert _t("selfeval", "c", due=TODAY - timedelta(days=2)).layer_on(TODAY) == "today"
    assert _t("selfeval", "d", due=TODAY + timedelta(days=7)).layer_on(TODAY) == "week"
    assert _t("kb_gap", "e", due=TODAY + timedelta(days=20)).layer_on(TODAY) == "wait"
    assert _t("kb_content", "f", impact=0).layer_on(TODAY) == "wait"                  # 没有在办项目要用
    assert _t("kb_content", "g", impact=2).layer_on(TODAY) == "week"
    assert _t("poison", "h").layer_on(TODAY) == "today"                               # 投毒、交付链卡住置顶
    assert list(mt.LAYERS.values()) == ["今天必须", "本周", "可以等"]


def test_rank_is_layer_then_urgency_divided_by_hours_same_value_for_project_and_knowledge():
    tasks = [_t("kb_content", "知识-慢", impact=1),                      # 紧迫度 2，5 分钟
             _t("kb_compliance", "知识-快", impact=1),                   # 紧迫度 2，3 分钟 → 同紧迫度短的在前
             _t("confirmation", "项目-今天", urgent=True),
             _t("selfeval", "项目-本周", impact=1, due=TODAY + timedelta(days=3))]       # 紧迫度 2，2 分钟
    ranked = mt.rank(tasks, W, today=TODAY)
    assert [t.title for t in ranked] == ["项目-今天", "项目-本周", "知识-快", "知识-慢"]   # 同层项目、知识混排
    fast = ranked[2]
    assert fast.priority == round(fast.score / (fast.minutes / 60), 2)
    assert all(t.layer for t in ranked)


def test_knowledge_card_has_five_fixed_items():
    t = _t("kb_content", "L2-OPS v1 告警分级", impact=2, why="被 1 个在办项目、1 份交付件引用")
    t.fill()
    assert [x["label"] for x in t.card()] == ["做什么", "为什么", "初稿", "预计耗时", "截止"]
    assert all(x["value"] for x in t.card())
    assert _t("deliverable_review", "D4").card() == []                # 项目卡不套知识五项


# ---- 接口 ----

def test_api_returns_layer_group_domain_priority_and_counts():
    code = f"MT-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        p.deliverables = [Deliverable(code="D4", title="现状评估报告", status="review")]
        db.add(p)
        db.flush()
        db.add(Confirmation(project_id=p.id, kind="scope", title="确认值班模式", agent="方案设计 Agent",
                            recommendation="A", deliverable_code="D4"))
        db.commit()
    pm = create_user(("consultant",), {code: "manager"})
    with logged_in_client(app, pm) as c:
        body = c.get("/api/my-tasks").json()
    mine = [t for t in body["tasks"] if t["project_code"] == code]
    assert {t["kind"] for t in mine} == {"confirmation", "deliverable_review"}
    for t in mine:
        assert t["domain"] == "project" and t["group"] == "sign" and t["layer"] == "today"
        assert t["priority"] > 0 and t["know_type"] == "" and t["card"] == []
    assert set(body["layers"]) == set(mt.LAYERS) and set(body["groups"]) == set(mt.GROUPS)
    assert body["layers"]["today"]["count"] >= 2 and body["groups"]["sign"]["name"] == "签署与确认"
    assert body["domains"]["project"] >= 2


def test_api_knowledge_card_tag_type_and_five_items(monkeypatch):
    from app.models.kb import KbItem, KbReview, KbVersion
    expert, other = create_user(("knowledge_expert",)), create_user(("knowledge_expert",))
    monkeypatch.setattr(mt, "pick", lambda ref_id, authors, pool: expert[0])     # 只核卡片口径：分派固定给本人
    monkeypatch.setattr(mt, "GROUP_MIN", 10**9)   # #1275：未分批也合卡；本测试只看单卡口径，不让库里其他测试的条目并进来
    monkeypatch.setattr(mt, "cap_knowledge", lambda ranked, cap, minutes=None: (ranked, 0))
    tag = secrets.token_hex(3).upper()
    with SessionLocal() as db:
        item = KbItem(doc_id=f"L2-OPS-SOC-TPL-{tag}", layer="L2", domain="OPS", product="SOC", doc_type="TPL",
                      stage="S3", classification="internal", owner=other[0])
        db.add(item)
        db.flush()
        v = KbVersion(item_id=item.id, version=1, title=f"分层卡{tag}", body="正文", status="published",
                      source_type="public", created_by=other[0], submitted_by=other[0], sample_state="pending")
        db.add(v)
        db.flush()
        item.current_version_id = v.id
        db.add(KbReview(version_id=v.id, reviewer="kb-reviewer", review_role="agent", decision="approve", findings={}))
        db.commit()
    with logged_in_client(app, expert) as c:
        t = next(x for x in c.get("/api/my-tasks").json()["tasks"] if tag in x["title"])
    assert t["domain"] == "knowledge" and t["group"] == "approve" and t["know_type"] == "认可"
    assert t["layer"] == "wait"                                            # 没有在办项目引用
    assert [x["label"] for x in t["card"]] == ["做什么", "为什么", "初稿", "预计耗时", "截止"]
    assert other[0] not in str(t["card"])                                  # 卡上不点名作者


# ---- A84 补充：知识卡按人分派、每人只显示前 N 张 ----

def test_pick_rotates_among_eligible_excluding_authors():
    pool = ["e1", "e2", "e3"]
    assert {mt.pick(i, set(), pool) for i in range(6)} == set(pool)         # 轮转摊到每个人
    assert all(mt.pick(i, {"e2"}, pool) != "e2" for i in range(6))           # 作者不审自己的
    assert mt.pick(7, set(), pool) == mt.pick(7, set(), pool)                # 同一批人结果稳定
    assert mt.pick(3, {"e1"}, ["e1"]) == "e1"                                # 只有作者一人：单人团队照派
    assert mt.pick(3, set(), []) == ""


def test_cap_knowledge_keeps_top_n_knowledge_cards_and_all_others():
    ranked = mt.rank([_t("kb_content", f"k{i}", impact=i) for i in range(5)]
                     + [_t("poison", "p"), _t("deliverable_review", "d")], W, today=TODAY)
    shown, queued = mt.cap_knowledge(ranked, 2)
    assert queued == 3
    assert [t.title for t in shown if t.know_type] == ["k4", "k3"]           # 按排序值留前 2 张
    assert {"p", "d"} <= {t.title for t in shown}                             # 例外卡、项目卡不限


def test_sample_cards_go_to_one_expert_not_broadcast(monkeypatch):
    from sqlalchemy import select

    from app.core.permissions import KNOWLEDGE_EXPERT
    from app.models import User
    from app.models.kb import KbItem, KbVersion
    author = create_user(("knowledge_expert",))[0]
    create_user(("knowledge_expert",)), create_user(("knowledge_expert",))
    tag = secrets.token_hex(3).upper()
    with SessionLocal() as db:
        vids = []
        for i in range(3):
            item = KbItem(doc_id=f"L2-OPS-SOC-TPL-{tag}{i}", layer="L2", domain="OPS", product="SOC", doc_type="TPL",
                          stage="S3", classification="internal", owner=author)
            db.add(item)
            db.flush()
            v = KbVersion(item_id=item.id, version=1, title=f"分派{tag}{i}", body="正文", status="published",
                          source_type="public", created_by=author, submitted_by=author, sample_state="pending")
            db.add(v)
            db.flush()
            item.current_version_id = v.id
            vids.append(v.id)
        db.commit()
        pool = mt.holders(db, KNOWLEDGE_EXPERT)
        seen: dict[int, list[str]] = {vid: [] for vid in vids}
        for name in pool:
            u = db.scalar(select(User).where(User.username == name))
            for t in mt.collect(db, u, routed=True):
                for r in (t.refs or (t.ref_id,)) if t.kind == "sample" else ():   # #1275：未分批也合卡，看卡内各条
                    if r in seen:
                        seen[r].append(name)
        for vid, who in seen.items():
            assert who == [mt.pick(vid, {author}, pool)] and author not in who   # 恰好一人，不是作者
        monkeypatch.setenv("TASKS_KNOWLEDGE_CAP", "0")
        from app.core.config import get_settings
        get_settings.cache_clear()
        try:
            u = db.scalar(select(User).where(User.username == seen[vids[0]][0]))
            mine = mt.card_count([t for t in mt.split_long(mt.collect(db, u, routed=True)) if t.know_type])   # #1275：拆份仍算一张卡
            s = mt.summary(db, u)
            assert s["queued"] == mine and not any(t.know_type for t in s["tasks"])
            assert any(vids[1] in (t.refs or (t.ref_id,)) for t in mt.collect(db, u) if t.kind == "sample")   # 处理入口不收紧
        finally:
            get_settings.cache_clear()
