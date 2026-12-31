"""六期 #2498：知识侧联网搜索补缺口、时效监测与原文核对（负责人 12-30“同意”，决策记录 2026-12-30 两步法）。

只经 gateway.web_search(caller="knowledge")：只带公开问题（原件名称、文号、公开主题），网关限官方域名、过 guard、
写审计（只记长度、哈希、域名）。LLM_WEB_SEARCH 关着时网关是空实现，本模块各入口直接跳过、不发请求。
搜索结果只是“网络参考”：找到的网址写进缺口池 / 下发包，仍由采集机下载、批次哈希核对、走现有审核流程才入库。

- source_tier：来源分级（第 4 点）——官方发布（正式来源白名单或政府域名）可作依据；协会、起草单位解读、
  机构报告（.org.cn / .org / .edu.cn / .ac.cn）标“行业参考”；厂商、媒体、博客等其余一律不入库。
- find_official：按原件名称、文号搜官方原文网址；只取在正式来源白名单内的（采集机只下载白名单网址）。
- 第 1 点（原件找不到）：disposition.execute 对“原件找不到、没有白名单原网址”（NO_SOURCE）和“重采超期仍找不到”
  的版本先搜一次（每版本一次、每轮至多 BATCH 条），找到即转重采（再失败按 12-25 拍板下线），找不到照旧驳回回流。
- fill_gaps（第 1 点，缺口清单）：来源确认队列与“暂无可用来源”的缺口还没有正文网址的，搜到白名单内原文网址即写
  source_url（source_via=web），暂无可用来源的放回计划。每周缺口池任务里先于来源推荐 Agent 跑。
- watch（第 2 点）：每周按主题搜新发布、征求意见稿、废止公告；官方新发布记缺口信号（lifecycle）进采集；
  废止、修订、代替公告点名的已发布依据标待复查（recheck，重算取代关系）；征求意见稿只计数、不入库。
- cross_check（第 3 点）：抽检前按原件名称搜官方原文网址，作“网络参考”附在抽检输入里（不改 agents/*.md），
  结果（找到与否、与来源说明是否同主机）记进抽检 findings。
审计、日志不记原文，只记条数。
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..core import audit
from ..core.config import get_settings
from ..core.db import utcnow
from ..models import AuditLog, KbGap, KbItem, KbVersion
from ..services import gateway
from . import acquisition as acq
from . import sources

OFFICIAL, INDUSTRY, EXCLUDED = "official", "industry", "excluded"
TIER_LABELS = {OFFICIAL: "官方发布（可作依据）", INDUSTRY: "行业参考（不作依据）", EXCLUDED: "不入库"}
_GOV = ("gov.cn",)
_INDUSTRY = ("org.cn", "edu.cn", "ac.cn", "owasp.org", "cisecurity.org", "cloudsecurityalliance.org")  # 不含裸 org：任意 .org 不算行业参考
BATCH = 50                 # disposition 每轮至多搜这么多条（worker 每小时一轮）
GAP_BATCH = 30             # fill_gaps 每周至多搜这么多个缺口
WATCH_DAYS = 6             # watch 一周一次（缺口池任务按存量也会触发，6 天内跑过即跳过）
WATCH_TOPICS = ("网络安全等级保护", "数据安全", "个人信息保护", "商用密码应用", "关键信息基础设施安全保护",
                "金融行业网络安全", "电力监控系统安全防护", "工业控制系统安全")
WATCH_ACTION, GAP_ACTION = "kb.web_watch", "kb.web_gap"
_ABOLISH = re.compile(r"废止|失效|废除|修订|修正|代替|替代|新版")
_DRAFT = re.compile(r"征求意见")
_QUOTED = re.compile(r"《([^《》]{4,80})》")
log = logging.getLogger(__name__)


def enabled() -> bool:
    s = get_settings()
    return bool(s.llm_web_search and s.llm_base_url)


def _host(url: str) -> str:
    try:
        u = urlsplit(url.strip())
    except ValueError:
        return ""
    return (u.hostname or "").lower() if u.scheme in ("http", "https") else ""


def source_tier(url: str) -> str:
    """第 4 点来源分级：正式来源白名单或政府域名 → 官方；协会、起草单位、机构 → 行业参考；其余（厂商、媒体、博客）不入库。"""
    host = _host(url)
    if not host:
        return EXCLUDED
    if sources.is_official(url) or any(host == d or host.endswith("." + d) for d in _GOV):
        return OFFICIAL
    if any(host.endswith("." + d) for d in _INDUSTRY):
        return INDUSTRY
    return EXCLUDED


def _search(db: Session, question: str, actor: str) -> list[dict]:
    """调网关第一步；被拒绝、拦截、失败或空实现都返回空列表（不影响主流程）。"""
    try:
        r = gateway.web_search(db, question, caller="knowledge", actor=actor)
    except (gateway.WebSearchRefused, gateway.BlockedError, gateway.GatewayError) as e:
        log.info("知识侧联网搜索未成：%s", type(e).__name__)
        return []
    return list(r.refs) if r.enabled else []


def find_official(db: Session, name: str, code: str = "", *, actor: str = "platform",
                  whitelist: tuple[str, ...] | None = None) -> str:
    """按原件名称、文号搜官方原文网址；只取正式来源白名单内、不是目录页的。标题含名称的优先；找不到返回空串。"""
    name, code = (name or "").strip(), (code or "").strip()
    if not name and not code:
        return ""
    q = f"查找《{name}》{(' ' + code) if code else ''}的官方发布原文网址（政府部门或标准化机构官网原文页）"
    refs = _search(db, q, actor)
    wl = sources.official_whitelist_urls() if whitelist is None else whitelist
    ok = [r for r in refs if acq.in_whitelist(r["url"], wl) and not urlsplit(r["url"]).path.endswith("/")]
    ok.sort(key=lambda r: not (name and name in (r.get("title") or "")))
    return ok[0]["url"] if ok else ""


def fill_gaps(db: Session, *, actor: str = "platform", limit: int = GAP_BATCH) -> dict[str, int]:
    """第 1 点（缺口清单）：来源确认队列、暂无可用来源里还没有正文网址的缺口，搜到白名单内原文网址即写 source_url。"""
    from . import gap_pool

    if not enabled():
        return {"asked": 0, "found": 0}
    rows = list(db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.source_url == "",
                                               KbGap.plan.in_(("confirm", gap_pool.UNAVAILABLE)))
                           .order_by(KbGap.updated_at, KbGap.id).limit(limit)))
    if not rows:
        return {"asked": 0, "found": 0}
    wl = gap_pool.whitelist(db)
    found, now = 0, utcnow()
    with sources.official_whitelist(wl):
        for g in rows:
            key = g.gap_key
            url = "" if key.startswith(("http://", "https://")) else find_official(db, key, actor=actor, whitelist=wl)
            g.updated_at = now                     # 轮转：没找到的排到下周队尾
            if url:
                found += 1
                g.source_url, g.source_via = url[:500], "web"
                if g.plan == gap_pool.UNAVAILABLE:     # 有了新网址，放回计划再试（失败一次即回到暂无可用来源）
                    g.plan, g.unavailable_at, g.manual_reason = "", None, ""
                    g.attempts = gap_pool.MAX_ATTEMPTS - 1
    db.commit()
    audit.record(db, actor=actor, action=GAP_ACTION, result="allowed", asked=len(rows), found=found)
    return {"asked": len(rows), "found": found}


def _published_docs(db: Session) -> list[KbVersion]:
    return list(db.scalars(select(KbVersion).options(selectinload(KbVersion.item))
                           .join(KbItem, KbItem.current_version_id == KbVersion.id)
                           .where(KbVersion.status == "published", KbItem.doc_type == "SRC",
                                  KbItem.retired.is_(False))))


def _mark_recheck(docs: list[KbVersion], title: str) -> int:
    """废止、修订、代替公告点名的已发布依据（标题里书名号内含原件名称）标待复查；已在复查队列里的不重复标。"""
    from .recheck import OPEN_STATES

    names = set(_QUOTED.findall(title)) or {title}
    n = 0
    for v in docs:
        ref = (v.ref_document or "").strip().strip("《》")
        if len(ref) < 6 or v.recheck_state in OPEN_STATES or not any(ref in x for x in names):
            continue
        v.recheck_state, v.recheck_at = "pending", utcnow()
        v.recheck_reason = "联网时效监测：官方发布了废止、修订或代替公告，待复查取代关系（#2498）"
        n += 1
    return n


def watch(db: Session, today: date, *, actor: str = "platform", topics: tuple[str, ...] = WATCH_TOPICS,
          force: bool = False) -> dict[str, Any]:
    """第 2 点：每周按主题搜新发布、征求意见稿、废止公告。官方新发布记缺口信号进采集；废止、修订公告点名的已发布依据
    标待复查；征求意见稿只计数；行业参考、不入库的只计数。审计只记条数。"""
    out: dict[str, Any] = {"topics": 0, "new": 0, "drafts": 0, "rechecked": 0, "industry": 0, "excluded": 0}
    if not enabled():
        return out
    since = utcnow() - timedelta(days=WATCH_DAYS)
    if not force and db.scalar(select(AuditLog.id).where(AuditLog.action == WATCH_ACTION,
                                                         AuditLog.at >= since).limit(1)) is not None:
        return {**out, "skipped": True}
    from . import gap_pool

    wl = gap_pool.whitelist(db)
    docs = _published_docs(db)
    week = f"watch-{today.isocalendar()[0]}w{today.isocalendar()[1]:02d}"
    signals: list[acq.Signal] = []
    seen: set[str] = set()
    with sources.official_whitelist(wl):
        for t in topics:
            out["topics"] += 1
            for r in _search(db, f"近一个月{t}方面新发布的法规、标准、征求意见稿和废止公告，列出官方原文网址", actor):
                url, title = r["url"], r.get("title") or ""
                if url in seen:
                    continue
                seen.add(url)
                tier = source_tier(url)
                if tier != OFFICIAL:
                    out[tier] += 1
                    continue
                if _DRAFT.search(title):
                    out["drafts"] += 1
                    continue
                if _ABOLISH.search(title):
                    out["rechecked"] += _mark_recheck(docs, title)
                if acq.in_whitelist(url, wl):
                    signals.append(acq.Signal(url[:500], "lifecycle", week, impact=2, authority=1))
        db.commit()
        if signals:
            gap_pool.record(db, signals)
    out["new"] = len(signals)
    audit.record(db, actor=actor, action=WATCH_ACTION, result="allowed", **out)
    return out


def cross_check(db: Session, v: KbVersion, *, actor: str = "platform") -> dict[str, Any]:
    """第 3 点：抽检前按原件名称搜官方原文网址，作网络参考（不作依据）。返回 findings 段：searched、found、same_host、url。"""
    if not enabled() or not (v.ref_document or "").strip():
        return {}
    url = find_official(db, v.ref_document, v.ref_code or "", actor=actor)
    m = re.search(r"https?://[^\s，。；、）)]+", v.source_detail or "")
    same = bool(url and m and _host(url) == _host(m.group(0)))
    return {"searched": True, "found": bool(url), "same_host": same, "url": url[:500]}

