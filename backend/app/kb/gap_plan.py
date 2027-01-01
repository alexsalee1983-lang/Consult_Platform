"""五期 B45：公司知识缺口分流与行动计划（在 gap_pool 缺口池、gap_loop 缺格转缺口的基础上）。

分流（资料类型见 app/kb/gap_route.py，与知识健康缺格状态同一张表）：
- 法规标准 → collect 自动获取：照旧走每周计划、来源推荐、采集机下发（gap_pool / gap_loop），这里不派人；
- 模板与基线 → draft Agent 起草出认可卡：起草稿进公司做法确认队列（B17），专家在“我的任务”里认可，这里不派人；
- 公司做法 → extract 萃取题：派给做过同类项目（同产品、已验收或在做）的人，在投料箱里回答；
- 案例与样例 → solicit 征集卡：同样派给做过同类项目的人，把定稿交付件里可沉淀的部分去标识后投料；
- 暂无可用来源（获取失败满 3 次）→ project 等项目沉淀：不派人，等项目做出来（结项复盘、B46 静默萃取）。
优先级（六期 B78 口径 v3.4）：B70 对账缺口（app/kb/reconcile.gap_list）的排序值 = 受益章节严重度 ÷ 预估工时
写进 score；demand 只记评测集倒推的在做项目数（提示用，不进排序值）；派题与“我的任务”按排序值从高到低，同分再按需要日期。需要日期 need_by 仍按评测集
每章交付步骤大致所在周（STEP_WEEK）减项目当前周倒推（只作同分时的次序与提示）；每人同时最多 MAX_OPEN 张。
超时沿用交付侧确认卡口径（app/project/loops.py）：3 个工作日未处理标已提醒，7 天未处理升级知识管理员；
只提高待办排序、不阻塞交付，不代人决定。槽位补齐后缺口由 gap_loop 自动关闭，卡片随之消失。
只看缺口键、类型、项目数和周次，不读项目资料、不调模型；审计只记计数。
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import aware, utcnow
from ..models import KbGap, KbItem, KbUpload, KbVersion, Project, ProjectConfig, ProjectMember, User
from ..products.config import DEFAULT_PRODUCT
from . import assembly_eval, gap_pool, gap_route, reconcile
from ..core.errors import ServiceError

ROUTES = {"collect": "自动获取", "draft": "认可卡", "extract": "萃取题", "solicit": "征集卡", "project": "等项目沉淀"}
_KIND_ROUTE = {"basis": "collect", "template": "draft", "practice": "extract", "case": "solicit"}
ASSIGNED = ("extract", "solicit")
STEP_WEEK = {"facts": 1, "survey": 1, "gap": 3, "policy": 5, "design_doc": 6}   # 交付步骤大致在第几周用到
DEFAULT_WEEK = 4
MAX_OPEN = 3
ACTION = {"extract": "请在投料箱里写下你们的做法（勿写客户原文）",
          "solicit": "请把定稿交付件里可沉淀的部分去标识后投到投料箱"}


# #1234 K2 ③a：投料后格子没变好——处理到哪一步，或对账仍不可用的原因与下一步（按钮文字、去处）
PROCESSING = ("received", "parsed", "deid_pending")
FAILED = ("deid_rejected", "failed")
REVIEWING = ("draft", "in_review", "candidate")
NEXT = {"none": ("再投料", "仍没有可用条目：投的料没补上这个格子，请再投或转给更熟的人"),
        "stale": ("投新版本", "现有条目已过时，请投新版本"),
        "untrusted": ("看条目", "条目还没被认可（等级不够或有冲突未决），已在专家认可队列"),
        "notfound": ("去挂载", "条目在库里但按槽位检索找不到，请给它挂上控制项")}


class GapPlanError(ServiceError):
    pass


def _products(db: Session) -> dict[int, str]:
    """未删除、未终止项目 → 产品代号（没有配置快照的一期项目算 SOC）。"""
    from ..project.practice import real    # 练习项目（每人一份）不计需求、不算做过同类项目

    rows = dict(db.execute(select(ProjectConfig.project_id, ProjectConfig.product)).all())
    return {pid: rows.get(pid) or DEFAULT_PRODUCT for pid in db.scalars(select(Project.id).where(
        Project.deleted_at.is_(None), Project.terminated_on.is_(None), real()))}


def _evalsets(paths: list[Path] | None) -> list[dict]:
    out = []
    for path in paths if paths is not None else assembly_eval.evalset_paths():
        try:
            out.append(assembly_eval.load(path))
        except assembly_eval.AssemblyEvalError:
            continue
    return out


def demand(db: Session, today: date, paths: list[Path] | None = None,
           prod: dict[int, str] | None = None) -> dict[str, dict]:
    """缺口键 → 需要日期、涉及项目、产品。只算在做 / 即将开工（未验收、未终止、未删除）的项目。"""
    live = list(db.execute(select(Project.id, Project.week).where(
        Project.deleted_at.is_(None), Project.terminated_on.is_(None), Project.accepted_on.is_(None))).all())
    prod = _products(db) if prod is None else prod
    out: dict[str, dict] = {}
    for data in _evalsets(paths):
        mine = [(pid, week or 1) for pid, week in live if prod.get(pid) == data["product"]]
        for ch in data["chapters"]:
            at = STEP_WEEK.get(str(ch["step"]), DEFAULT_WEEK)
            for key in map(str, ch["expect"]):
                d = out.setdefault(key, {"need_by": None, "projects": set(), "products": set()})
                d["products"].add(data["product"])
                for pid, week in mine:
                    by = today + timedelta(weeks=max(0, at - week))
                    d["need_by"] = by if d["need_by"] is None else min(d["need_by"], by)
                    d["projects"].add(pid)
    return out


def _veterans(db: Session, products: set[str], prod: dict[int, str] | None = None) -> list[str]:
    """做过同类项目的人：同产品项目（已验收或在做、未删除、未终止）的成员，在职。prod：已查好的 _products。"""
    pids = [pid for pid, p in (_products(db) if prod is None else prod).items() if p in products]
    if not pids:
        return []
    return sorted(set(db.scalars(select(User.username).join(ProjectMember, ProjectMember.user_id == User.id)
                                 .where(ProjectMember.project_id.in_(pids), User.is_active.is_(True)))))


def route(db: Session, today: date, *, paths: list[Path] | None = None, now: datetime | None = None,
          actor: str = "platform") -> dict[str, int]:
    """给所有未关闭缺口定去向、排需要日期，派萃取题与征集卡，再走一遍提醒。"""
    now = now or utcnow()
    prod = _products(db)                               # #2558：demand 与 _assign 共用一份
    dem = demand(db, today, paths, prod)
    rec = {g["key"]: g for g in reconcile.gap_list(db)[0]}
    gaps = list(db.scalars(select(KbGap).where(KbGap.status == "open")))
    items = {i.import_key: i for i in db.scalars(select(KbItem).where(
        KbItem.import_key.in_([g.gap_key for g in gaps])))}
    routed = 0
    for g in gaps:
        item = items.get(g.gap_key)
        kind = gap_route.kind_of(item.doc_type if item else "", item.layer if item else "", g.need)
        r = "project" if g.plan == gap_pool.UNAVAILABLE else _KIND_ROUTE[kind]
        if "define" in (g.kinds or {}):                # #1689：知识管理员定义过需求，固定转 Agent 起草（gap_ops.define）
            r = "draft"
        d = dem.get(g.gap_key)
        g.need_by, g.demand = (d["need_by"], len(d["projects"])) if d else (None, 0)
        if g.due and (g.need_by is None or g.due < g.need_by):   # 六期 A101：项目预检倒排的期限（due）不被冲掉
            g.need_by = g.due
        if g.gap_key in rec:                           # 排序值（对账缺口，口径 v3.4：严重度 ÷ 工时，不乘项目需求）
            g.score = rec[g.gap_key]["sort"]
        if r != g.route:
            g.route, g.routed_at, g.assignee, g.remind_stage = r, now, "", 0
            routed += 1
    db.flush()
    products = {k: set(d["products"]) for k, d in dem.items()}
    for k, g in rec.items():
        products.setdefault(k, set()).update(g["products"])
    assigned = _assign(db, gaps, products, now, prod)
    db.commit()
    reminded = remind(db, now)
    counts = Counter(g.route for g in gaps)
    audit.record(db, actor=actor, action="kb.gap_plan", result="allowed", routed=routed, assigned=assigned,
                 reminded=reminded, **{f"n_{k}": counts.get(k, 0) for k in ROUTES})
    return {"routed": routed, "assigned": assigned, "reminded": reminded}


def _order(g: KbGap) -> tuple:
    """统一紧迫度排序值（score）从高到低；同分按需要日期、涉及项目数。"""
    return (-(g.score or 0), g.need_by is None, g.need_by or date.max, -g.demand, g.id)


def _assign(db: Session, gaps: list[KbGap], products: dict[str, set[str]], now: datetime,
            prod: dict[int, str] | None = None) -> int:
    todo = sorted((g for g in gaps if g.route in ASSIGNED and not g.assignee), key=_order)
    if not todo:
        return 0
    load = Counter(db.scalars(select(KbGap.assignee).where(KbGap.status == "open", KbGap.assignee != "")))
    prod = _products(db) if prod is None else prod     # #2558：只查一次，_veterans 按产品集合缓存
    vets: dict[frozenset[str], list[str]] = {}
    n = 0
    for g in todo:
        want = frozenset(products.get(g.gap_key) or {DEFAULT_PRODUCT})
        if want not in vets:
            vets[want] = _veterans(db, set(want), prod)
        pool = [u for u in vets[want]
                if u not in (g.passed or []) and load[u] < MAX_OPEN]
        if not pool:
            continue                                   # 没人可派：留空，等下次计划
        who = min(pool, key=lambda u: (load[u], u))
        g.assignee, g.routed_at, g.remind_stage = who, now, 0
        load[who] += 1
        n += 1
    return n


def remind(db: Session, now: datetime | None = None) -> int:
    """3 个工作日未处理标已提醒，7 天未处理升级知识管理员；只改排序，不代人决定。"""
    from ..project.loops import workdays_between
    from ..services.rule_set import task_timeouts

    now = now or utcnow()
    remind_days, escalate = task_timeouts(db)            # #1525：任务超时读交付规则
    n = 0
    for g in db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.route.in_(ASSIGNED), KbGap.assignee != "",
                                            KbGap.remind_stage < 2)):
        at = aware(g.routed_at) or now
        stage = 2 if now - at >= timedelta(days=escalate) else (
            1 if workdays_between(at.date(), now.date()) >= remind_days else 0)
        if stage > g.remind_stage:
            g.remind_stage = stage
            n += 1
    db.commit()
    return n


def open_assigned(db: Session) -> list[KbGap]:
    """派出未结的萃取题、征集卡（#1403：负责人取舍卡逐位专家收集待办时共用一次读取）。"""
    return list(db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.route.in_(ASSIGNED), KbGap.assignee != "")))


def tasks(db: Session, user: User, roles: set[str], pool: list[KbGap] | None = None) -> list[dict]:
    """我的任务：派给本人的萃取题、征集卡；知识管理员另看已升级的。pool：已读好的 open_assigned（不传则按人查）。"""
    from ..core.permissions import KNOWLEDGE_ADMIN

    admin = KNOWLEDGE_ADMIN in roles
    if pool is None:
        cond = KbGap.assignee == user.username
        if admin:
            cond = cond | (KbGap.remind_stage >= 2)
        pool = list(db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.route.in_(ASSIGNED),
                                                   KbGap.assignee != "", cond)))
    else:
        pool = [g for g in pool if g.assignee == user.username or (admin and g.remind_stage >= 2)]
    from ..project.loops import remind_text
    from ..services.rule_set import task_timeouts

    timeouts = task_timeouts()
    rows = []
    for g in sorted(pool, key=_order):
        mine = g.assignee == user.username
        suffix = remind_text(g.remind_stage, "知识管理员", timeouts)
        rows.append({"ref_id": g.id, "title": f"{ROUTES[g.route]}：{g.gap_key}{suffix}",
                     "link": f"/kb/intake?gap={g.id}", "act": "", "mine": mine, "need_by": g.need_by,
                     "demand": g.demand, "stage": g.remind_stage,
                     "situation": ACTION[g.route] if mine else f"派给 {g.assignee}，超时未处理，请改派或自己补",
                     "created_at": aware(g.routed_at) or aware(g.opened_at), "_gap": g})
    _after_intake(db, rows)
    for r in rows:
        del r["_gap"]
    return rows


def note_intake(db: Session, gap_id: int, upload_id: int) -> None:
    """投料箱点“补这个”投的料：在缺口事件里记投料记号（不算信号），缺口卡据此看处理到哪、对账为何仍不可用。"""
    g = db.get(KbGap, gap_id)
    ref = f"{gap_pool.INTAKE}{upload_id}"
    if g is not None and ref not in (g.events or []):
        g.events = [*(g.events or []), ref]
        db.commit()


def _last_upload(g: KbGap) -> int | None:
    ids = [int(e[len(gap_pool.INTAKE):]) for e in g.events or [] if str(e).startswith(gap_pool.INTAKE)]
    return max(ids) if ids else None


def _reasons(db: Session, keys: set[str]) -> dict[str, list[str]]:
    """对账缺口的原因（reconcile.REASONS 的键）；对账里已没有的键不在结果里（已补上，等 gap_loop 关）。"""
    return {g["key"]: g["reasons"] for g in reconcile.gap_list(db)[0] if g["key"] in keys}


def _after_intake(db: Session, rows: list[dict]) -> None:
    """有投料记号的卡：处理中 / 没通过 / 审核中 / 已补上 / 对账仍不可用（写原因、给下一步）。只在真有投料时才对账。"""
    ups = {r["ref_id"]: u for r in rows if (u := _last_upload(r["_gap"]))}
    if not ups:
        return
    status = dict(db.execute(select(KbUpload.id, KbUpload.status).where(KbUpload.id.in_(set(ups.values())))).all())
    vers: dict[int, list[tuple[int, str]]] = {}
    for vid, uid, st in db.execute(select(KbVersion.id, KbVersion.upload_id, KbVersion.status).where(
            KbVersion.upload_id.in_(set(ups.values())))):
        vers.setdefault(uid, []).append((vid, st))
    done = {gid for gid, u in ups.items() if status.get(u) not in PROCESSING + FAILED
            and not any(st in REVIEWING for _, st in vers.get(u, []))}
    why = _reasons(db, {r["_gap"].gap_key for r in rows if r["ref_id"] in done}) if done else {}
    for r in rows:
        u = ups.get(r["ref_id"])
        if u is None or not r["mine"]:
            continue
        if status.get(u) in PROCESSING:
            r["situation"] = "已投料，处理中（解析、去标识），处理完平台自动对账"
        elif status.get(u) in FAILED:
            r["situation"], r["act"] = "投的料没通过（去标识退回或解析失败），请改好后重新投", "重新投料"
        elif r["ref_id"] not in done:
            r["situation"] = "已投料，条目审核中，认可发布后平台自动对账"
        elif not (rs := why.get(r["_gap"].gap_key)):
            r["situation"] = "已投料，对账已补上，下次巡检自动关卡"
        else:
            words = "、".join(reconcile.REASONS[x] for x in rs)
            act, text = NEXT[rs[0]]
            r["situation"], r["act"] = f"已投料，对账仍不可用（{words}）：{text}", act
            if rs[0] == "untrusted" and vers.get(u):
                r["link"] = f"/kb/card/version?version={max(v for v, _ in vers[u])}"
            elif rs[0] == "notfound":
                from .link_pool import LOW_LINK
                r["link"] = LOW_LINK


def _key_products(key: str) -> set[str]:
    if reconcile.slot_product(key):
        return {reconcile.slot_product(key)}
    for data in _evalsets(None):
        if any(key in map(str, ch["expect"]) for ch in data["chapters"]):
            return {data["product"]}
    return {DEFAULT_PRODUCT}


def pass_on(db: Session, user: User, gap_id: int, *, now: datetime | None = None) -> dict:
    """“我不熟，转给别人”：只有被派的人能转；改派给下一位做过同类项目的人，没人可派就留空等下次计划。"""
    g = db.get(KbGap, gap_id)
    if g is None or g.status != "open" or g.assignee != user.username:
        raise GapPlanError(404, "没有这项待办")
    g.passed = sorted({*(g.passed or []), user.username})
    g.assignee, g.remind_stage = "", 0
    _assign(db, [g], {g.gap_key: _key_products(g.gap_key)}, now or utcnow())
    db.commit()
    audit.record(db, actor=user.username, action="kb.gap_pass", result="allowed", gap=g.id,
                 reassigned=bool(g.assignee))
    return {"id": g.id, "reassigned": bool(g.assignee)}
