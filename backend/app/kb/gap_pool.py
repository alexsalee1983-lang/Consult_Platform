"""三期 B25②：知识缺口池的持久化、每周计划任务、关闭率（表 kb_gaps，知识区迁移 k0019）。

合并、打分、排计划的规则在 app/kb/acquisition.py（B25①，纯逻辑）；本模块只负责落表：
- record：信号按 gap_key 并入未关闭的缺口，同一事件编号只算一次；已关闭的缺口又来新信号就重新打开。
- first_collect：立即全量（kb-acquire-now），只给从没登记过缺口的正式来源记首采信号，再放大 cap 排一次计划。
- patrol：每周任务先给每个正式来源登记一条定时巡检信号（事件编号按 ISO 周，同周不重复，采集关闭后下周重开）。
- run_week：每周后台任务（worker 每周排一次 kb.gap_week），白名单取 B16 正式来源的网址前缀；cap 只限来源确认，
  直接采集不占（#2246），下发包另按 DISPATCH_MAX 每轮限网址数，
  结果写回每个缺口的 plan / score / planned_at；审计只记各路数量。
- close / stats：关闭原因固定四类；关闭率与平均关闭时长供 F2 看板。
- confirm_queue / decide_confirm：知识审批队列“来源确认”类。本周落在 confirm 的缺口按网址主机分组（编号类一组）；
  知识管理员批量确认或不做。确认可顺带登记一个候选来源（必须覆盖这批网址），缺口标 confirmed，
  仍要等来源由另一人批准转正式、进白名单，下周任务才把它排进 direct 出下发包；不做即关闭（dropped）。
- dispatch_package / import_return：本周“直接采集”的缺口出下发包（只有网址与规则）；采集机回传批次先 verify_return，
  通过才关缺口（collected）并交 kb-source-publish；审计只记数量和问题类别，不记文件名。
- mark_manual / manual_queue（四期 B25）：采集机取不到的网址（回传 manifest 的 failed）转“需人工下载”（plan manual，
  记原因类别）；资料仓 backlog 的老条目用 kb-gap-manual 登记。人工上传原件的处理在 app/kb/gap_manual.py。
- 四期 B41：缺口键是编号时，source_url 记要取的正文网址（来源推荐 Agent 或栏目页解析给出），计划、下发、回传都按
  target()（source_url 优先，否则 gap_key）；获取失败（采集机取不到、人工上传核对不过）计 attempts，满 MAX_ATTEMPTS 次
  标“暂无可用来源”（plan unavailable），每月自动再试（app/kb/gap_loop.py retry_unavailable）。
  回传批次里的栏目页由 gap_loop.expand_listings 解析出白名单内的正文链接，登记为下一轮直接采集的缺口，栏目页本身不入库。
不存原文：gap_key 是编号或网址，events 只是事件编号（acquisition.EVENT_REF 校验）。
"""
from __future__ import annotations

import json
import secrets
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.db import aware, utcnow
from ..core.permissions import KNOWLEDGE_ADMIN, roles_of
from ..models import AuditLog, KbDispatchPack, KbGap, KbSource, User
from ..services import jobs
from . import acquisition as acq
from . import doc_code
from . import source_registry as reg

JOB_KIND = "kb.gap_week"
CLOSE_REASONS = {"published": "已入库", "collected": "已采集", "dropped": "不做", "duplicate": "重复"}
DEFAULT_CAP = 20                 # 每周来源确认（要人确认）上限；直接采集不占（#2246）
# #2246：下发包每轮网址上限，独立于 DEFAULT_CAP。下发包每小时出一次、按分数取前 N，采到 / 转人工的缺口离开 direct 后
# 下一轮自动补位，所以它只限采集机单包规模（每网址至多 rule.max_files 个文件），不限每天产出；kb-acquire-dispatch --max 可改
DISPATCH_MAX = 500
DISPATCH_FLOOR = 50              # 负责人 12-27：分批放量，在途上限 = 近 24 小时初审流出，夹在 FLOOR～MAX 之间
CONFIRMED = "confirmed"          # 来源确认已通过、等来源转正式
MANUAL = "manual"                # 需人工下载：采集机取不到，等人上传原件
UPLOADED = "uploaded"            # 原件已上传、后台核对入库中
INTAKE = "intake:"               # #1234 K2：events 里的投料记号（intake:<上传编号>），不算信号
UNAVAILABLE = "unavailable"      # 暂无可用来源：获取失败满 MAX_ATTEMPTS 次，每月自动再试（四期 B41）
LEGAL = "legal"                  # 来源确认卡“转法务”（总成 6.5 D1）：等法务意见，不关闭、不重排
HELD = (MANUAL, UPLOADED, UNAVAILABLE, LEGAL)   # 每周计划不再重排这几类
MAX_ATTEMPTS = 3
DECISIONS = ("approve", "reject", "legal")


def record(db: Session, signals: list[acq.Signal]) -> list[KbGap]:
    merged = acq.merge_signals(signals)          # 校验触发源与事件编号
    rows: list[KbGap] = []
    now = utcnow()
    for g in merged:
        row = db.scalar(select(KbGap).where(KbGap.gap_key == g.key))
        if row is None:
            row = KbGap(gap_key=g.key, kinds={}, events=[], impact=g.impact, due=g.due, authority=g.authority,
                        opened_at=now, updated_at=now)
            db.add(row)
        new_events = [e for e in g.events if e not in (row.events or [])]
        if not new_events:
            rows.append(row)
            continue
        if row.status == "closed":
            row.status, row.closed_at, row.close_reason, row.plan = "open", None, "", ""
            row.reopened = (row.reopened or 0) + 1
            row.opened_at = now
        kinds = dict(row.kinds or {})
        for s in signals:
            if s.key == g.key and s.event_ref in new_events:
                kinds[s.kind] = kinds.get(s.kind, 0) + 1
        row.kinds = kinds
        row.events = [*(row.events or []), *new_events]
        row.impact = max(row.impact or 0, g.impact)
        if g.due and (row.due is None or g.due < row.due):
            row.due = g.due
        row.authority = min(row.authority or 3, g.authority)
        row.updated_at = now
        rows.append(row)
    db.commit()
    return rows


def target(row: KbGap) -> str:
    """要去取的网址：来源推荐或栏目页解析给的正文网址优先，否则缺口键本身（四期 B41）。"""
    return row.source_url or row.gap_key


def _open_by_url(db: Session, url: str) -> list[KbGap]:
    return list(db.scalars(select(KbGap).where(KbGap.status == "open",
                                               (KbGap.gap_key == url) | (KbGap.source_url == url))
                           .order_by(KbGap.id)))


def whitelist(db: Session) -> tuple[str, ...]:
    return tuple(db.scalars(select(KbSource.url).where(KbSource.status == "active").order_by(KbSource.url)))


def run_week(db: Session, today: date, *, thresholds: dict[str, int] | None = None, cap: int = DEFAULT_CAP,
             actor: str = "platform") -> dict[str, int]:
    wl = whitelist(db)
    rows = list(db.scalars(select(KbGap).where(KbGap.status == "open").order_by(KbGap.id)))
    # 来源确认过的缺口不再回队列：来源转正式（进白名单）后直接采集，之前一直等着
    held = [r for r in rows if r.plan == CONFIRMED and not acq.in_whitelist(target(r), wl)]
    # 来源转正式后的确认缺口、带白名单内正文网址的缺口（B41 来源推荐 / 栏目页解析）直接采集
    promoted = {r.gap_key for r in rows if r.plan not in HELD and (r.plan == CONFIRMED or r.source_url)
                and acq.in_whitelist(target(r), wl)}
    manual = [r for r in rows if r.plan in HELD and r.plan != LEGAL]
    legal = sum(1 for r in rows if r.plan == LEGAL)
    # 没有评测集的格（B53，gap_loop.EVALSET）靠内容线补评测集；方法、实践槽位缺口（slot:，六期 B70）由 B45 分流给
    # Agent 起草、专家补，都不排进采集计划；知识管理员定义过需求的（#1689，kinds 有 define）转 Agent 起草，也不排
    rows = [r for r in rows if r not in held and r.plan not in HELD and not r.gap_key.startswith(("evalset:", "slot:"))
            and "define" not in (r.kinds or {})]
    gaps = {r.gap_key: acq.Gap(key=r.gap_key, kinds=dict(r.kinds or {}), events=signal_events(r),
                               impact=r.impact, due=r.due, authority=r.authority) for r in rows}
    # #2246：promoted 是直接采集，不占来源确认名额
    plan = acq.plan_week([g for k, g in gaps.items() if k not in promoted], today, thresholds=thresholds or {},
                         whitelist=wl, cap=cap)
    now = utcnow()
    lanes = {"direct": [gaps[k] for k in sorted(promoted)] + plan.direct, "confirm": plan.confirm,
             "deferred": plan.deferred, "waiting": plan.waiting}
    lane_of = {g.key: lane for lane, gs in lanes.items() for g in gs}
    for r in rows:
        r.plan = lane_of.get(r.gap_key, "")
        r.score = acq.score(gaps[r.gap_key], today)
        r.planned_at = now
        r.updated_at = now
    db.commit()
    out = {lane: len(gs) for lane, gs in lanes.items()}
    if held:
        out[CONFIRMED] = len(held)
    if manual:
        out[MANUAL] = len(manual)
    if legal:
        out[LEGAL] = legal
    audit.record(db, actor=actor, action="kb.gap.week", result="allowed", today=today.isoformat(), **out)
    return out


def signal_events(row: KbGap) -> list[str]:
    """缺口的信号事件（去掉投料记号，免得投一次料就抬高采集排序）。"""
    return [e for e in row.events or [] if not str(e).startswith(INTAKE)]


def close(db: Session, key: str, reason: str, *, now: datetime | None = None, actor: str = "platform") -> KbGap:
    if reason not in CLOSE_REASONS:
        raise ValueError(f"关闭原因只能是：{'、'.join(CLOSE_REASONS)}")
    row = db.scalar(select(KbGap).where(KbGap.gap_key == key, KbGap.status == "open"))
    if row is None:
        raise LookupError("没有这个未关闭的缺口")
    row.status, row.close_reason, row.plan = "closed", reason, ""
    row.closed_at = now or utcnow()
    row.updated_at = row.closed_at
    db.commit()
    audit.record(db, actor=actor, action="kb.gap.close", result="allowed", reason=reason, gap_id=row.id)
    return row


def stats(db: Session) -> dict:
    """关闭率 = 已关闭 / 全部；平均关闭时长按天，只算已关闭的。"""
    rows = list(db.scalars(select(KbGap)))
    closed = [r for r in rows if r.status == "closed" and r.closed_at is not None]
    days = [(aware(r.closed_at) - aware(r.opened_at)).total_seconds() / 86400 for r in closed]  # type: ignore[operator]
    by_reason: dict[str, int] = {}
    for r in closed:
        by_reason[r.close_reason] = by_reason.get(r.close_reason, 0) + 1
    return {"total": len(rows), "open": len(rows) - len(closed), "closed": len(closed),
            "close_rate": round(len(closed) / len(rows), 4) if rows else 0.0,
            "avg_close_days": round(sum(days) / len(days), 2) if days else 0.0, "by_reason": by_reason}


def confirm_queue(db: Session) -> list[dict[str, Any]]:
    rows = db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.plan == "confirm")
                      .order_by(KbGap.score.desc(), KbGap.id))
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        u = urlsplit(r.gap_key)
        group = (u.hostname or "").lower() if u.scheme in ("http", "https") and u.hostname else "编号"
        groups.setdefault(group, []).append({
            "id": r.id, "gap_key": r.gap_key, "kinds": dict(r.kinds or {}), "impact": r.impact, "due": r.due,
            "authority": r.authority, "score": r.score, "opened_at": r.opened_at})
    return [{"group": g, "items": items} for g, items in groups.items()]


def decide_confirm(db: Session, user: User, gap_ids: list[int], decision: str,
                   source: dict[str, str] | None = None) -> dict[str, Any]:
    """只限知识管理员。approve：缺口标 confirmed，带 source 则登记候选来源；reject：关闭（dropped）；
    legal：转法务，缺口保持未关闭、标 legal，移出确认队列、每周计划不重排（总成 6.5 D1）。"""
    if KNOWLEDGE_ADMIN not in roles_of(db, user.id):
        raise reg.SourceError(403, "只有知识管理员能确认来源")
    if decision not in DECISIONS:
        raise reg.SourceError(422, "决定只能是 approve、reject 或 legal")
    ids = sorted(set(gap_ids))
    rows = list(db.scalars(select(KbGap).where(KbGap.id.in_(ids), KbGap.status == "open", KbGap.plan == "confirm")))
    if not ids or len(rows) != len(ids):
        raise reg.SourceError(422, "有缺口不在来源确认队列里")
    code = None
    if decision == "approve" and source:
        prefix = str(source.get("url", "")).strip()
        if not all(acq.in_whitelist(r.gap_key, (prefix,)) for r in rows):
            raise reg.SourceError(422, "登记的来源地址必须覆盖这批缺口的网址")
        code = reg.create(db, user, **source).code
    now = utcnow()
    for r in rows:
        if decision == "approve":
            r.plan, r.updated_at = CONFIRMED, now
        elif decision == LEGAL:
            r.plan, r.updated_at = LEGAL, now
        else:
            r.status, r.close_reason, r.plan, r.closed_at, r.updated_at = "closed", "dropped", "", now, now
    db.commit()
    audit.record(db, actor=user.username, action="kb.gap.confirm", result="allowed", decision=decision,
                 count=len(rows), source=code or "")
    return {"decided": len(rows), "source": code}


# #1977（总成 6.5 链路 A 前半段）：五态按链路顺序，全部由回传与核对自动推进，没有人工按钮。
# 已下发（导出登记）→ 已回传（上传回传批次、后台核对中）→ 核对不过：整包拒收；核对通过且包内缺口都有了结果：核对通过；
# 核对通过但包内还有缺口没回传：采集中（下一批回传后再判）。
PACK_STATUS = {"dispatched": "已下发", "collecting": "采集中", "returned": "已回传", "passed": "核对通过",
               "rejected": "整包拒收"}
PACK_OPEN = ("dispatched", "collecting", "returned")      # 还在等回传或核对的包
# #1983 AC-kact-15：回传核对命中类别（acquisition.verify_return 问题前缀）→ 界面用词；详情只给类别与计数，不给文件名、网址、正文
CHECK_LABEL = {"manifest": "缺回传清单", "path": "文件路径不合规", "offlist": "白名单外网址", "missing": "清单里的文件缺失",
               "sha256": "批次哈希不符", "extra": "清单外多出文件"}


def dispatch_package(db: Session, rule: dict[str, Any] | None = None, *, actor: str = "cli") -> dict[str, Any]:
    """本周计划为 direct（白名单内外部变化）的未关闭缺口出下发包；白名单外的 build_dispatch 直接拒绝。"""
    return dispatch_with_pack(db, rule, limit=dispatch_limit(db), actor=actor)[0]


def dispatch_limit(db: Session) -> int:
    """每轮下发包在途网址上限（负责人 12-27“合并后分批放量，每日上限与审核消化量挂钩”）：
    取近 24 小时初审流出条数，夹在 DISPATCH_FLOOR～DISPATCH_MAX；采到的缺口离开 direct 后才补位，不一次放出全部。"""
    from . import flow_beat     # flow_beat 引用本模块，这里延迟导入
    now = utcnow()
    out = flow_beat._reviewed(db, flow_beat.REVIEW_ROLES, now - timedelta(hours=24), now)
    return max(DISPATCH_FLOOR, min(DISPATCH_MAX, out))


def dispatch_with_pack(db: Session, rule: dict[str, Any] | None = None, *, limit: int = DISPATCH_MAX,
                       actor: str = "cli") -> tuple[dict[str, Any], str]:
    """出下发包并登记进 kb_dispatch_packs（#1815），返回（下发包，包号）；没有网址不登记，包号空串。
    下发包本身格式不变（采集机只认 format、tasks），包号只在平台侧登记。每包至多 limit 个网址（按分数，#2246）。"""
    wl = whitelist(db)
    urls: list[str] = []
    gap_ids: list[int] = []
    for r in db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.plan == "direct")
                        .order_by(KbGap.score.desc(), KbGap.id)):
        u = target(r)
        if acq.in_whitelist(u, wl) and (u in urls or len(urls) < limit):
            gap_ids.append(r.id)
            if u not in urls:
                urls.append(u)
    pkg = acq.build_dispatch(urls, wl, rule)
    code = _register_pack(db, urls, gap_ids, actor) if urls else ""
    audit.record(db, actor=actor, action="kb.gap.dispatch", result="allowed", tasks=len(pkg["tasks"]), pack=code)
    return pkg, code


def _register_pack(db: Session, urls: list[str], gap_ids: list[int], actor: str) -> str:
    """同一周、同一组网址、还没回传的包沿用原包号（重复导出不重复登记）。"""
    y, w, _ = utcnow().isocalendar()
    batch = f"{y}-W{w:02d}"
    for p in db.scalars(select(KbDispatchPack).where(KbDispatchPack.batch == batch,
                                                     KbDispatchPack.status == "dispatched")):
        if sorted(p.urls or []) == sorted(urls):
            if sorted(p.gap_ids or []) != sorted(gap_ids):
                p.gap_ids = sorted(set(p.gap_ids or []) | set(gap_ids))
                db.commit()
            return p.code
    p = KbDispatchPack(code=f"tmp-{secrets.token_hex(6)}", batch=batch, gap_ids=gap_ids, urls=urls,
                       created_by=actor[:64])
    db.add(p)
    db.flush()
    p.code = f"PK-{p.id:04d}"
    db.commit()
    return p.code


def _pending(db: Session, p: KbDispatchPack) -> int:
    """包内还在等采集机回传的缺口数（还开着、还是直接采集）；采到、转人工、暂无来源的都不算。"""
    ids = [int(g) for g in p.gap_ids or []]
    if not ids:
        return 0
    return len(list(db.scalars(select(KbGap.id).where(KbGap.id.in_(ids), KbGap.status == "open",
                                                       KbGap.plan == "direct"))))


def mark_returned(db: Session, urls: set[str]) -> list[str]:
    """#1977：收到回传批次（核对还没跑）→ 网址对上的在途包标已回传。返回包号。"""
    done: list[str] = []
    for p in db.scalars(select(KbDispatchPack).where(KbDispatchPack.status.in_(("dispatched", "collecting")))
                        .order_by(KbDispatchPack.id)) if urls else []:
        if urls & set(p.urls or []):
            p.status = "returned"
            done.append(p.code)
    db.commit()
    return done


def revert_returned(db: Session, urls: set[str]) -> None:
    """#1977：回传批次没进核对（已处理过、跳过）→ 已回传的包退回原状态：回传过一批的采集中，否则已下发。"""
    for p in db.scalars(select(KbDispatchPack).where(KbDispatchPack.status == "returned")) if urls else []:
        if urls & set(p.urls or []):
            p.status = "collecting" if p.return_batch else "dispatched"
    db.commit()


def fail_returned(db: Session, urls: set[str], *, actor: str = "system", ref: str = "") -> list[str]:
    """核对没跑成（后台任务或命令行异常）→ 仍停在已回传的包转整包拒收（出“我的任务”例外卡，重新导出即消失）；审计只记类别与计数。"""
    done: list[str] = []
    now = utcnow()
    for p in db.scalars(select(KbDispatchPack).where(KbDispatchPack.status == "returned")
                        .order_by(KbDispatchPack.id)) if urls else []:
        if urls & set(p.urls or []):
            p.status, p.problems, p.returned_at = "rejected", 1, now
            if ref:
                p.return_batch = ref[:64]
            done.append(p.code)
    db.commit()
    if done:
        audit.record(db, actor=actor, action="kb.gap.return", result="blocked", batch=ref, problems={"job_error": 1},
                     packs=len(done))
    return done


def _settle_packs(db: Session, urls: set[str], ok: bool, ref: str, problems: int) -> list[str]:
    """回传核对后按网址对上在途的包：不通过 → 整包拒收；通过 → 包内缺口都有了结果核对通过，否则采集中；
    记回传批次哈希前缀。返回包号。"""
    if not urls:
        return []
    done: list[str] = []
    now = utcnow()
    for p in db.scalars(select(KbDispatchPack).where(KbDispatchPack.status.in_(PACK_OPEN))
                        .order_by(KbDispatchPack.id)):
        if urls & set(p.urls or []):
            p.status = ("collecting" if _pending(db, p) else "passed") if ok else "rejected"
            p.return_batch, p.problems, p.returned_at = ref[:64], (0 if ok else problems), now
            done.append(p.code)
    db.commit()
    return done


def _manifest_urls(batch: Path) -> set[str]:
    try:
        rows = json.loads((batch / acq.RETURN_MANIFEST).read_text(encoding="utf-8"))["files"]
        return {str(r["url"]) for r in rows if isinstance(r, dict) and r.get("url")}
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def pack_codes_by_gap(db: Session) -> dict[int, str]:
    """缺口编号 → 最近一个包含它的下发包号（缺口与补齐“去补”直达那一行）。"""
    out: dict[int, str] = {}
    for p in db.scalars(select(KbDispatchPack).order_by(KbDispatchPack.id)):
        for g in p.gap_ids or []:
            out[int(g)] = p.code
    return out


def packs(db: Session, limit: int = 50) -> list[dict[str, Any]]:
    """来源与采集页下发包表：按包号逐行，新的在前；只有编号、计数、状态与批次哈希前缀。"""
    rows = db.scalars(select(KbDispatchPack).order_by(KbDispatchPack.id.desc()).limit(limit))
    return [{"code": p.code, "batch": p.batch, "gap_ids": list(p.gap_ids or []), "gaps": len(p.gap_ids or []),
             "urls": len(p.urls or []), "status": p.status, "status_label": PACK_STATUS.get(p.status, p.status),
             "return_batch": p.return_batch, "problems": p.problems, "created_at": p.created_at,
             "returned_at": p.returned_at} for p in rows]


def pack_detail(db: Session, code: str) -> dict[str, Any] | None:
    """#1907 AC-kact-15：下发包详情——包内网址（公开白名单网址）、缺口编号与核对结果（问题数、回传批次哈希前缀）。"""
    p = db.scalar(select(KbDispatchPack).where(KbDispatchPack.code == code))
    if p is None:
        return None
    later = _redispatched(db, p)
    return {"code": p.code, "batch": p.batch, "gap_ids": list(p.gap_ids or []), "urls": list(p.urls or []),
            "status": p.status, "status_label": PACK_STATUS.get(p.status, p.status), "return_batch": p.return_batch,
            "problems": p.problems, "created_at": p.created_at, "returned_at": p.returned_at, "redispatched": later,
            "pending": _pending(db, p) if p.status in PACK_OPEN else 0, "check": _check_result(db, p)}


def _check_result(db: Session, p: KbDispatchPack) -> dict[str, Any] | None:
    """#1983 AC-kact-15：核对结果——按回传批次哈希前缀找核对审计 kb.gap.return，只取命中类别与计数。
    还没有回传批次核对过（已下发、已回传）返回 None；采集中且有回传批次 = 上一批核对通过。"""
    if p.status not in ("passed", "rejected", "collecting") or not p.return_batch:
        return None
    cats: dict[str, int] = {}
    if p.status == "rejected":
        for a in db.scalars(select(AuditLog).where(AuditLog.action == "kb.gap.return",
                                                    AuditLog.detail.contains(p.return_batch))
                              .order_by(AuditLog.id.desc()).limit(20)):
            try:
                d = json.loads(a.detail or "{}")
            except ValueError:
                continue
            if isinstance(d, dict) and d.get("batch") == p.return_batch:
                raw = d.get("problems")
                cats = {str(k): int(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
                break
    rows = [{"key": k, "label": CHECK_LABEL.get(k, "其他问题"), "count": cats[k]} for k in sorted(cats)]
    if p.status != "rejected":
        return {"ok": True, "reason": "批次哈希一致，网址都在白名单内", "categories": rows}
    why = "、".join(f"{r['label']} {r['count']} 处" for r in rows) or f"{p.problems} 处问题"
    return {"ok": False, "reason": f"整包拒收：{why}", "categories": rows}


def _redispatched(db: Session, p: KbDispatchPack) -> str:
    """拒收包之后又导出了含同一网址的包 → 那个包号（拒收已处理）；否则空串。"""
    mine = set(p.urls or [])
    for q in db.scalars(select(KbDispatchPack).where(KbDispatchPack.id > p.id).order_by(KbDispatchPack.id)):
        if mine & set(q.urls or []):
            return q.code
    return ""


def rejected_open(db: Session) -> list[KbDispatchPack]:
    """#1907 AC-kact-06：整包拒收、还没重新下发的包（我的任务出卡；重新导出含同一网址的包后卡自动消失）。"""
    return [p for p in db.scalars(select(KbDispatchPack).where(KbDispatchPack.status == "rejected")
                                  .order_by(KbDispatchPack.id)) if not _redispatched(db, p)]


def import_return(db: Session, batch: Path, *, actor: str = "cli") -> tuple[acq.ReturnReport, int]:
    """回传批次核对；通过的按 manifest 里的网址关闭对应缺口（collected）。返回（核对结果，关闭数）。"""

    urls = _manifest_urls(batch)
    mark_returned(db, urls)   # #1977：命令行、定时扫描入口同样经过已回传（上传入口在 gap_return.upload 先标）
    try:
        return _import_checked(db, batch, actor)
    except Exception:
        db.rollback()
        fail_returned(db, urls, actor=actor)    # 异常时包不留在已回传
        raise


def _import_checked(db: Session, batch: Path, actor: str) -> tuple[acq.ReturnReport, int]:
    from . import gap_loop

    report = acq.verify_return(batch, whitelist(db))
    try:
        ref = gap_loop.batch_ref(batch)         # #978：批次哈希前缀，来源与采集页“最近采集批次”用
    except OSError:
        ref = ""
    if not report.ok:
        cats: dict[str, int] = {}
        for p in report.problems:
            c = p.split(":", 1)[0]
            cats[c] = cats.get(c, 0) + 1
        _settle_packs(db, _manifest_urls(batch), False, ref, len(report.problems))
        audit.record(db, actor=actor, action="kb.gap.return", result="blocked", batch=ref, files=report.count, problems=cats)
        return report, 0
    manifest = json.loads((batch / acq.RETURN_MANIFEST).read_text(encoding="utf-8"))
    rows = manifest["files"]

    wl = whitelist(db)
    listing, report.body = gap_loop.classify(batch, rows, wl)
    closed = 0
    for url in sorted({str(r["url"]) for r in rows}):          # 栏目页本身也算采到了（正文链接转下一轮）
        for g in _open_by_url(db, url):
            close(db, g.gap_key, "collected", actor=actor)
            closed += 1
    failed = manifest.get("failed") if isinstance(manifest, dict) else None
    failed = failed if isinstance(failed, list) else []
    from . import url_streak           # 六期 #2231：同一网址连续失败 3 次出例外卡，成功一次清零（审计只记哈希）
    url_streak.note(db, {str(r["url"]) for r in rows},
                    [(str(f["url"]), acq.manual_reason(str(f.get("reason", ""))))
                     for f in failed if isinstance(f, dict) and str(f.get("url", "")).strip()], actor=actor)
    for f in failed:
        url = str(f.get("url", "")) if isinstance(f, dict) else ""
        for row in _open_by_url(db, url) if url else []:
            if row.plan in HELD:
                continue
            reason = acq.manual_reason(str(f.get("reason", "")))
            if note_failure(db, row, actor=actor) == UNAVAILABLE:
                report.unavailable += 1
            else:
                mark_manual(db, row.gap_key, reason, actor=actor)
                report.manual += 1
    _settle_packs(db, {str(r["url"]) for r in rows}, True, ref, 0)
    report.listing = sorted(listing)
    report.next_round = gap_loop.expand_listings(db, batch, rows, listing, wl, actor=actor)
    extra = {k: v for k, v in (("manual", report.manual), ("unavailable", report.unavailable),
                               ("listing", len(report.listing)), ("next_round", report.next_round)) if v}
    audit.record(db, actor=actor, action="kb.gap.return", result="allowed", batch=ref, files=report.count, closed=closed, **extra)
    return report, closed


def recent_returns(db: Session, limit: int = 10) -> list[dict[str, Any]]:
    """#978 AD18：最近的采集回传批次（审计 kb.gap.return），只有时间、批次哈希前缀、条数与核对结果。"""
    out: list[dict[str, Any]] = []
    for a in db.scalars(select(AuditLog).where(AuditLog.action == "kb.gap.return")
                        .order_by(AuditLog.id.desc()).limit(limit)):
        try:
            d = json.loads(a.detail or "{}")
        except ValueError:
            d = {}
        d = d if isinstance(d, dict) else {}
        problems = d.get("problems") if isinstance(d.get("problems"), dict) else {}
        out.append({"at": a.at, "batch": str(d.get("batch", "")), "ok": a.result == "allowed",
                    "files": int(d.get("files") or 0), "closed": int(d.get("closed") or 0),
                    "manual": int(d.get("manual") or 0), "problems": sum(int(v) for v in problems.values())})
    return out


def source_summary(db: Session, packs_limit: int = 200) -> list[dict[str, Any]]:
    """#2454（60-v10 kopsk“来源与采集”表）：按权威类别汇总——白名单网址数（正式来源，同 whitelist）、最近采集
    （最近一个回传过且含该类网址的下发包的回传时间）、核验失败数（那一包整包拒收时的问题数，否则 0）。只读计数。"""
    groups: dict[str, list[str]] = {}
    for s in db.scalars(select(KbSource).where(KbSource.status == "active")
                        .order_by(KbSource.authority_level, KbSource.authority_kind, KbSource.url)):
        groups.setdefault(s.authority_kind, []).append(s.url)
    packs = list(db.scalars(select(KbDispatchPack).where(KbDispatchPack.returned_at.is_not(None))
                            .order_by(KbDispatchPack.returned_at.desc(), KbDispatchPack.id.desc()).limit(packs_limit)))
    out: list[dict[str, Any]] = []
    for kind, wl in groups.items():
        last = next((p for p in packs if any(acq.in_whitelist(u, wl) for u in (p.urls or []))), None)
        out.append({"kind": kind, "urls": len(wl), "last_at": last.returned_at if last else None,
                    "failed": int(last.problems or 0) if last and last.status == "rejected" else 0})
    return out


def weekly_returns(db: Session, weeks: int = 8, today: date | None = None) -> list[dict[str, Any]]:
    """#2189（60-v10 kopsk“采集量 · 近 8 周”）：按 ISO 周汇总回传核对审计 kb.gap.return——通过文件数、整批拒收文件数与批次数。
    只读计数；拒收审计自 #2189 起带 files，旧记录没有按 0 计、批次照数。"""
    today = today or utcnow().date()
    first = today - timedelta(days=today.weekday() + 7 * (weeks - 1))
    out: list[dict[str, Any]] = [
        {"week": f"W{(first + timedelta(weeks=i)).isocalendar().week:02d}", "start": str(first + timedelta(weeks=i)),
         "passed": 0, "rejected": 0, "rejected_batches": 0} for i in range(weeks)]
    since = aware(datetime.combine(first, datetime.min.time()))
    for a in db.scalars(select(AuditLog).where(AuditLog.action == "kb.gap.return", AuditLog.at >= since)):
        i = (aware(a.at).date() - first).days // 7
        if not 0 <= i < weeks:
            continue
        try:
            d = json.loads(a.detail or "{}")
        except ValueError:
            d = {}
        files = int(d.get("files") or 0) if isinstance(d, dict) else 0
        if a.result == "allowed":
            out[i]["passed"] += files
        else:
            out[i]["rejected"] += files
            out[i]["rejected_batches"] += 1
    return out


def note_failure(db: Session, row: KbGap, *, actor: str = "platform") -> str:
    """获取失败一次（四期 B41）：attempts 加一，满 MAX_ATTEMPTS 次标暂无可用来源；返回缺口的新 plan（未满时不改）。
    来源推荐给的网址失败了就清掉，下次重新推荐。"""
    row.attempts = (row.attempts or 0) + 1
    if row.source_via == "agent":
        row.source_url = ""
    row.updated_at = utcnow()
    if row.attempts >= MAX_ATTEMPTS:
        row.plan, row.unavailable_at = UNAVAILABLE, row.updated_at
    db.commit()
    if row.plan == UNAVAILABLE:
        audit.record(db, actor=actor, action="kb.gap.unavailable", result="allowed", gap_id=row.id,
                     attempts=row.attempts)
    return row.plan


def mark_manual(db: Session, key: str, reason: str, *, create: bool = False, event_ref: str = "",
                actor: str = "platform") -> KbGap:
    """缺口转“需人工下载”。create：没有未关闭的缺口就按业务需求信号新建（资料仓 backlog 老条目用）。"""
    if reason not in acq.MANUAL_REASONS:
        raise ValueError(f"原因只能是：{'、'.join(acq.MANUAL_REASONS)}")
    row = db.scalar(select(KbGap).where(KbGap.gap_key == key, KbGap.status == "open"))
    if row is None:
        if not create:
            raise LookupError("没有这个未关闭的缺口")
        record(db, [acq.Signal(key, "business", event_ref or f"manual-{utcnow():%Y%m%d}", impact=3)])
        row = db.scalar(select(KbGap).where(KbGap.gap_key == key, KbGap.status == "open"))
        assert row is not None
    row.plan, row.manual_reason, row.updated_at = MANUAL, reason, utcnow()
    db.commit()
    audit.record(db, actor=actor, action="kb.gap.manual", result="allowed", reason=reason, gap_id=row.id)
    return row


def manual_queue(db: Session) -> list[dict[str, Any]]:
    """需人工下载清单（含已上传处理中的），分数高的在前；in_whitelist：网址在正式来源里，上传后能直接入库。"""
    wl = whitelist(db)
    rows = db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.plan.in_(HELD))
                      .order_by(KbGap.score.desc(), KbGap.id))
    out = []
    for r in rows:
        is_url = urlsplit(r.gap_key).scheme in ("http", "https")
        out.append({"id": r.id, "gap_key": r.gap_key, "plan": r.plan, "reason": r.manual_reason,
                    "reason_label": acq.MANUAL_REASONS.get(r.manual_reason, ""), "is_url": is_url,
                    "need": r.need, "attempts": r.attempts, "unavailable": r.plan == UNAVAILABLE,
                    "in_whitelist": is_url and acq.in_whitelist(r.gap_key, wl), "impact": r.impact,
                    "authority": r.authority, "score": r.score, "opened_at": r.opened_at, "updated_at": r.updated_at})
    return out



PUBLISH_COLUMNS = ["文件名", "名称", "文号/标准号", "版本", "发布机关", "原网址", "现行状态", "获取方式", "sha256"]


def _head(path: Path) -> str:
    """正文开头（抽文号用）：网页、文本直接取；PDF、Office 解析后取，不做文字识别；解析不了返回空串。"""
    from . import collector_screen, parse

    if path.suffix.lower() in collector_screen.TEXT_EXT:
        return collector_screen.excerpt(path)
    try:
        return parse.parse(path.name, path.read_bytes(), allow_ocr=False).full_text()[:doc_code.HEAD_CHARS]
    except (parse.ParseError, OSError, ValueError):
        return ""


def publish_manifest(db: Session, batch: Path, skip: frozenset[str] | set[str] = frozenset(),
                     screen: bool = True) -> tuple[str, list[str]]:
    """回传批次 → 下载清单 CSV（供 kb-source-publish）：名称、发布机关取来源登记表里网址前缀最长匹配的正式来源。

    找不到登记来源的文件不进清单，返回文件名列表，由人登记来源后再导；现行状态先记“现行”，生命周期由 B26 跟踪。
    screen=False：SRC 积压回扫（#2065）重建已入库批次的清单，不再调采集初筛（不经模型）。
    """
    import csv
    import io

    from . import prereview

    rows = json.loads((batch / acq.RETURN_MANIFEST).read_text(encoding="utf-8"))["files"]
    srcs = list(db.scalars(select(KbSource).where(KbSource.status == "active")))  # 与 whitelist() 同口径
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=PUBLISH_COLUMNS, lineterminator=chr(10))
    w.writeheader()
    unmatched: list[str] = []
    keep: list[dict] = []
    src: dict[str, KbSource] = {}
    for r in rows:
        if str(r.get("file", "")) in skip:             # 栏目页（B41）不入库，只用来出下一轮下发包
            continue
        url = str(r.get("url", ""))
        hits = [s for s in srcs if acq.in_whitelist(url, (s.url,))]
        if not hits:
            unmatched.append(str(r.get("file", "")))
            continue
        s = max(hits, key=lambda x: len(x.url))
        title = ""
        if str(r["file"]).lower().endswith((".html", ".htm", ".shtml")):    # 网页正文用页面标题（B41，免得同源各页同名）
            from . import gap_loop

            title = gap_loop.page_title((batch / str(r["file"])).read_bytes())
        keep.append({**r, "title": title})
        src[str(r["file"])] = s
    dropped: dict[str, str] = {}
    if keep and screen and get_settings().kb_collector_screen:     # 六期 G3：采集初筛在平台内经网关（知识采集 Agent），只去掉“丢弃”的
        from . import collector_screen

        dropped = collector_screen.screen(db, batch, keep, src).dropped
    for r in keep:
        if str(r["file"]) in dropped:
            continue
        s = src[str(r["file"])]
        name, head = r["title"] or s.name, _head(batch / str(r["file"]))      # #1749：文号/标准号按程序规则抽
        code = doc_code.extract_code(name, head, str(r["file"]))
        version = doc_code.law_version(head) if not code and prereview.is_law(name) else ""
        w.writerow({"文件名": r["file"], "名称": name, "文号/标准号": code, "版本": version,
                    "发布机关": s.publisher, "原网址": r.get("url", ""),
                    "现行状态": "现行", "获取方式": "已下载", "sha256": str(r.get("sha256", "")).lower()})
    return out.getvalue(), unmatched

def patrol(db: Session, today: date) -> int:
    """正式来源定时巡检：白名单内的定时巡检缺口由 run_week 排进 direct、出下发包。"""
    y, w, _ = today.isocalendar()
    ref = f"patrol-{y}W{w:02d}"
    srcs = db.scalars(select(KbSource).where(KbSource.status == "active").order_by(KbSource.id)).all()
    if srcs:
        record(db, [acq.Signal(s.url, "schedule", ref, authority=s.authority_level or 3) for s in srcs])
    return len(srcs)


def first_collect(db: Session, today: date, *, cap: int = 2000, actor: str = "cli") -> dict[str, int]:
    """立即全量（负责人 2026-11-27）：从没登记过缺口的正式来源记一条首采信号，再按放大的 cap 排一次计划。
    已采过、已关闭的缺口不重开；之前因每周上限顺延的未关闭缺口一并排进来。"""
    seen = set(db.scalars(select(KbGap.gap_key)))
    srcs = [s for s in db.scalars(select(KbSource).where(KbSource.status == "active").order_by(KbSource.id))
            if s.url not in seen]
    if srcs:
        ref = f"first-{today:%Y%m%d}"
        record(db, [acq.Signal(s.url, "schedule", ref, authority=s.authority_level or 3) for s in srcs])
    return {"new": len(srcs), **run_week(db, today, cap=cap, actor=actor)}


@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext | None) -> None:
    from ..core.db import SessionLocal

    today = date.fromisoformat(payload["today"]) if payload.get("today") else utcnow().date()
    from . import gap_loop

    with SessionLocal() as db:
        gap_loop.feed(db, today)                # 四期 B41（六期改接 B70 对账）：对账缺口、引用缺失、法规换版、依据到期 → 缺口；已补齐的关闭
        gap_loop.retry_unavailable(db, today)   # 暂无可用来源满一个月再试
        patrol(db, today)
        from . import web_find

        web_find.watch(db, today)               # 六期 #2498：联网时效监测（LLM_WEB_SEARCH 关着跳过；6 天内跑过跳过）
        web_find.fill_gaps(db)                  # 六期 #2498：缺口先联网搜官方原文网址，再排计划、再来源推荐
        run_week(db, today, cap=int(payload.get("cap", DEFAULT_CAP)))
        gap_loop.recommend_week(db)             # 来源推荐 Agent（经网关；没接模型或命中率低于门槛时不调）
        from . import gap_plan

        gap_plan.route(db, today)               # 五期 B45：按资料类型分流、按即将开工项目排优先级、派萃取题与征集卡
