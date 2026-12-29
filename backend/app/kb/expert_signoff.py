"""六期 知识补齐③（#857；docs/知识中心开发计划v3.3.md 第六节“专家时间”）：槽位认可与 12 统一域复核推成任务卡。

- **槽位认可**：产品配置里 `expert_review: pending` 的章节槽位（Agent / 开发线 2 起草的 v0），按 产品 × 交付件 一张卡
  推到该产品专家的“我的任务”（产品 → 专家见配置 KB_SIGNOFF_OWNERS，默认 SOC:zj1,IRE:zj2；配置的人不是在用知识专家时
  在知识专家里按编号轮转定一人）。专家逐槽 采纳 / 修改（need、required、query）/ 驳回，结论进审计 kb.slot_signoff。
  认可按槽位内容指纹记：配置改了（开发线 2 按导出改 yaml 升版本）指纹变，仍是 pending 的会重新出卡。
- **12 统一域复核**：knowledge/controls/domains_v1.yaml 仍是 `expert_review: pending` 时，给每位配置的专家各一张卡
  （两位各 0.5 人天）；逐域 采纳 / 改名 / 驳回，进审计 kb.domain_review，按文件内容指纹记。
- **B76 复核关闭与升本体版本**：驳回须写理由（理由只记长度与摘要哈希）；当前版本的复核人全部提交后，自动把本体版本 +1
  （起点取统一域文件 version，之后取上一次升版），审计 kb.ontology_version 记前后版本、复核人、结论计数、改名与驳回的域
  和一句变更摘要；每个文件指纹只升一次。统一域增删（域 key 集合与上一次升版记下的不同）升大版本（v1.x → v2，#2390），
  审计另记 keys、added、removed；业务负责人批准后当天知识健康快照按新本体重算（owner_gate._apply_ontology）。知识健康快照记本体版本，趋势线在升版点标“口径变更”（health_snapshot.trend_v33）。
- 卡片预计分钟按条数估（槽位 8 分钟、域 20 分钟），进 A97 每周工时上限自动排，装不下的排队到下周。
- 平台不写仓库：`kb-signoff-export` 导出结论，由开发线 2 改 yaml、`expert_review: done`、升版本走 PR。
- 审计只记编号、指纹、结论与改后的配置值（槽位检索词、域名称是产品配置，不是客户内容），说明只记长度。
资质边界：只认可知识需求定义，不涉及测评或认证结论。
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.yamlx import yaml_load

from ..core import audit
from ..core.config import get_settings
from ..models import AuditLog, User
from ..core.errors import ServiceError

SLOT_ACTION = "kb.slot_signoff"
DOMAIN_ACTION = "kb.domain_review"
ONTOLOGY_ACTION = "kb.ontology_version"
SLOT_KIND, DOMAIN_KIND = "slot_signoff", "domain_review"
SLOT_DECISIONS = {"accept": "采纳", "modify": "修改", "reject": "驳回"}
DOMAIN_DECISIONS = {"accept": "采纳", "rename": "改名", "reject": "驳回"}
DOMAINS_FILE = Path("knowledge") / "controls" / "domains_v1.yaml"
LINK = "/kb/card/signoff"                     # #1234 K2：卡内处理，旧地址只做跳转
MAX_QUERY, MAX_NAME, MAX_NOTE, MAX_NEED = 200, 16, 500, 20


class SignoffError(ServiceError):
    pass


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def _ref(*parts: str) -> int:
    """稳定的卡片编号（int32 内）。"""
    return int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:7], 16)


def owners() -> dict[str, str]:
    """产品 → 认可专家用户名（配置 KB_SIGNOFF_OWNERS，例 SOC:zj1,IRE:zj2）。"""
    out: dict[str, str] = {}
    for part in get_settings().kb_signoff_owners.split(","):
        code, _, who = part.partition(":")
        if code.strip() and who.strip():
            out[code.strip().upper()] = who.strip()
    return out


def _assignee(want: str, ref: int, experts: list[str]) -> str:
    if want in experts:
        return want
    return experts[ref % len(experts)] if experts else ""


def _details(db: Session, action: str) -> Iterable[tuple[str, dict[str, Any]]]:
    for actor, d in db.execute(select(AuditLog.actor, AuditLog.detail).where(AuditLog.action == action,
                                                                             AuditLog.result == "ok")):
        try:
            yield actor, json.loads(d or "{}")
        except ValueError:
            continue


# ---- 槽位认可 ----

def _deliverable(chapter: str, step: str) -> str:
    parts = chapter.split(".")
    return parts[1] if len(parts) >= 2 else step


def slot_sig(slot: dict[str, Any]) -> str:
    return _sha({k: v for k, v in slot.items() if k != "expert_review"})


def _decided(db: Session) -> set[tuple[str, str, str]]:
    return {(str(d.get("product")), str(x.get("id")), str(x.get("sig")))
            for _, d in _details(db, SLOT_ACTION) for x in d.get("items") or []}


def pending_slots(db: Session, base: Path | None = None) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """（产品，交付件）→ 还没认可的槽位（ready 产品、expert_review 不是 done、本指纹没有结论）。"""
    from ..products import config

    done = _decided(db)
    out: dict[tuple[str, str], list[dict[str, Any]]] = {}
    cat = config.catalog() if base is None else config.load(base)   # #950：默认目录走带缓存的读取，不每次重解析 yaml
    for prod in cat.products.values():
        if prod.status != "ready":
            continue
        for step in prod.chain:
            for s in step.slots:
                if s.get("expert_review", "pending") == "done" or "id" not in s:
                    continue
                sig = slot_sig(dict(s))
                if (prod.code, str(s["id"]), sig) in done:
                    continue
                key = (prod.code, _deliverable(str(s.get("chapter") or ""), step.key))
                out.setdefault(key, []).append({**dict(s), "sig": sig, "step": step.key})
    return out


def slot_card_ref(product: str, deliverable: str) -> int:
    return _ref("signoff", product, deliverable)


def _find_card(db: Session, ref_id: int, base: Path | None) -> tuple[str, str, list[dict[str, Any]]]:
    for (prod, dl), slots in pending_slots(db, base).items():
        if slot_card_ref(prod, dl) == ref_id:
            return prod, dl, slots
    raise SignoffError(404, "这张认可卡不存在或已认可完")


def _clean_slot_item(raw: dict[str, Any], slot: dict[str, Any]) -> dict[str, Any]:
    from ..services import guard

    decision = str(raw.get("decision") or "")
    if decision not in SLOT_DECISIONS:
        raise SignoffError(422, f"槽位 {slot['id']} 的结论应为 采纳、修改 或 驳回")
    note = str(raw.get("note") or "")
    if len(note) > MAX_NOTE:
        raise SignoffError(422, f"说明不超过 {MAX_NOTE} 字")
    item: dict[str, Any] = {"id": slot["id"], "sig": slot["sig"], "decision": decision, "note_len": len(note)}
    if decision != "modify":
        return item
    changed = False
    if raw.get("need") is not None:
        need = raw["need"]
        if not isinstance(need, int) or isinstance(need, bool) or not 1 <= need <= MAX_NEED:
            raise SignoffError(422, f"槽位 {slot['id']} 的 need 应为 1～{MAX_NEED} 的整数")
        item["need"], changed = need, changed or need != slot.get("need")
    if raw.get("required") is not None:
        if not isinstance(raw["required"], bool):
            raise SignoffError(422, f"槽位 {slot['id']} 的 required 应为是或否")
        item["required"], changed = raw["required"], changed or raw["required"] != slot.get("required")
    if raw.get("query") is not None:
        q = " ".join(str(raw["query"]).split())
        if not q or len(q) > MAX_QUERY:
            raise SignoffError(422, f"槽位 {slot['id']} 的检索词应为 1～{MAX_QUERY} 字")
        if guard.check(q).blocked:
            raise SignoffError(422, "检索词含机密级内容，请改写")
        item["query"], changed = q, changed or q != slot.get("query")
    if not changed:
        raise SignoffError(422, f"槽位 {slot['id']} 选了修改，但没有改动；不改请选采纳")
    return item


def sign_slots(db: Session, user: User, ref_id: int, items: list[dict[str, Any]],
               base: Path | None = None) -> dict[str, Any]:
    """一次提交这张卡上部分或全部槽位的结论；没提交的槽位留在卡上。"""
    product, dl, slots = _find_card(db, ref_id, base)
    by_id = {str(s["id"]): s for s in slots}
    if not items:
        raise SignoffError(422, "至少给一个槽位下结论")
    clean, seen = [], set()
    for raw in items:
        sid = str(raw.get("id") or "")
        if sid not in by_id:
            raise SignoffError(422, f"这张卡上没有待认可的槽位 {sid}")
        if sid in seen:
            raise SignoffError(422, f"槽位 {sid} 重复")
        seen.add(sid)
        clean.append(_clean_slot_item(raw, by_id[sid]))
    audit.record(db, actor=user.username, action=SLOT_ACTION, result="ok", product=product, deliverable=dl,
                 ref_id=ref_id, items=clean)
    return {"ref_id": ref_id, "product": product, "deliverable": dl, "signed": len(clean),
            "left": len(slots) - len(clean)}


# ---- 12 统一域复核 ----

def _domains_doc(base: Path | None) -> dict[str, Any]:
    from ..products.config import catalog_dir

    path = (base or catalog_dir()) / DOMAINS_FILE
    if not path.is_file():
        return {}
    data = yaml_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def domains_pending(base: Path | None = None) -> tuple[str, list[dict[str, str]]]:
    """统一域文件仍待复核时返回（内容指纹，域列表）；已 done 或没有文件返回（"", []）。"""
    doc = _domains_doc(base)
    if not doc or doc.get("expert_review", "pending") == "done":
        return "", []
    domains = [{"key": str(d.get("key")), "name": str(d.get("name"))}
               for d in doc.get("domains") or [] if isinstance(d, dict) and d.get("key")]
    return _sha({k: v for k, v in doc.items() if k != "expert_review"}), domains


def domain_card_ref(sig: str, who: str) -> int:
    return _ref("domains", sig, who)


def _reviewed(db: Session, sig: str) -> set[str]:
    return {actor for actor, d in _details(db, DOMAIN_ACTION) if d.get("sig") == sig}


def domain_reviewers(db: Session, experts: list[str], base: Path | None = None) -> list[str]:
    """还没复核当前版本的人：配置里的在用知识专家；一个都不在时退回到知识专家里轮转定一人。"""
    sig, domains = domains_pending(base)
    if not domains:
        return []
    want = sorted({w for w in owners().values() if w in experts})
    if not want and experts:
        want = [experts[_ref("domains", sig) % len(experts)]]
    done = _reviewed(db, sig)
    return [w for w in want if w not in done]


def review_domains(db: Session, user: User, items: list[dict[str, Any]], base: Path | None = None,
                   experts: list[str] | None = None) -> dict[str, Any]:
    """逐域给结论，必须覆盖全部域（一次复核一份文件版本）；驳回须写理由。给了 experts 时，最后一位复核人提交后自动升本体版本。"""
    from ..services import guard

    sig, domains = domains_pending(base)
    if not domains:
        raise SignoffError(404, "统一控制域已复核完")
    if user.username in _reviewed(db, sig):
        raise SignoffError(409, "你已复核过这一版统一控制域")
    names = {d["key"]: d["name"] for d in domains}
    got: dict[str, dict[str, Any]] = {}
    for raw in items:
        key, decision = str(raw.get("key") or ""), str(raw.get("decision") or "")
        if key not in names:
            raise SignoffError(422, f"没有统一域 {key}")
        if decision not in DOMAIN_DECISIONS:
            raise SignoffError(422, f"统一域 {key} 的结论应为 采纳、改名 或 驳回")
        note = str(raw.get("note") or "")
        if len(note) > MAX_NOTE:
            raise SignoffError(422, f"说明不超过 {MAX_NOTE} 字")
        if decision == "reject" and not note.strip():
            raise SignoffError(422, f"驳回统一域 {key} 须写理由")
        if note and guard.check(note).blocked:
            raise SignoffError(422, "理由含机密级内容，请改写")
        item: dict[str, Any] = {"key": key, "decision": decision, "note_len": len(note)}
        if note:
            item["note_sha"] = hashlib.sha256(note.encode()).hexdigest()[:16]
        if decision == "rename":
            name = " ".join(str(raw.get("name") or "").split())
            if not name or len(name) > MAX_NAME or name == names[key]:
                raise SignoffError(422, f"统一域 {key} 的新名称应为 1～{MAX_NAME} 字且与原名不同")
            if guard.check(name).blocked:
                raise SignoffError(422, "名称含机密级内容，请改写")
            item["name"] = name
        got[key] = item
    missing = [k for k in names if k not in got]
    if missing:
        raise SignoffError(422, f"还有 {len(missing)} 个统一域没给结论：{'、'.join(missing)}")
    audit.record(db, actor=user.username, action=DOMAIN_ACTION, result="ok", sig=sig,
                 version=str(_domains_doc(base).get("version", "")), items=[got[k] for k in names])
    out: dict[str, Any] = {"sig": sig, "reviewed": len(got)}
    if experts is not None and not domain_reviewers(db, experts, base):
        card = _close_review(db, sig, base)
        if card:
            out["ontology_approval"] = card      # #1238：升版等业务负责人审批，批准后才记 kb.ontology_version
    return out


# ---- B76 本体版本 ----

def bump_version(v: str) -> str:
    """末尾数字 +1：v1 → v2，v1.9 → v1.10；没有数字的接 .2；空的从 v1 起。"""
    if not v:
        return "v1"
    m = re.search(r"(\d+)$", v)
    return f"{v[:m.start()]}{int(m.group(1)) + 1}" if m else f"{v}.2"


def bump_major(v: str) -> str:
    """大版本 +1、去掉小版本：v1 → v2，v1.9 → v2；没有数字的按 bump_version。"""
    m = re.search(r"\d+", v or "")
    return f"{v[:m.start()]}{int(m.group(0)) + 1}" if m else bump_version(v)


def _last_bump(db: Session) -> dict[str, Any]:
    last = db.scalar(select(AuditLog.detail).where(AuditLog.action == ONTOLOGY_ACTION, AuditLog.result == "ok")
                     .order_by(AuditLog.id.desc()).limit(1))
    try:
        d = json.loads(last) if last else {}
    except ValueError:
        d = {}
    return d if isinstance(d, dict) else {}


def ontology_version(db: Session, base: Path | None = None) -> str:
    """当前本体版本：最近一次自动升版的版本；还没升过取统一域文件 version。"""
    return str(_last_bump(db).get("version") or "") or str(_domains_doc(base).get("version") or "")


def _close_review(db: Session, sig: str, base: Path | None) -> int:
    """当前指纹的复核全部关闭：汇总结论，出本体升版的业务负责人审批卡（#1238，定稿 §三.5：统一域增删、本体大版本
    由业务负责人批），批准后才进审计 kb.ontology_version、升版；已升过返回 0，返回审批卡编号。"""
    from ..services import owner_gate

    if any(d.get("sig") == sig for _, d in _details(db, ONTOLOGY_ACTION)):
        return 0
    reviews = [(actor, d) for actor, d in _details(db, DOMAIN_ACTION) if d.get("sig") == sig]
    counts = {k: 0 for k in DOMAIN_DECISIONS}
    renamed: dict[str, str] = {}
    rejected: set[str] = set()
    for _, d in reviews:
        for x in d.get("items") or []:
            dec = str(x.get("decision"))
            if dec in counts:
                counts[dec] += 1
            if dec == "rename":
                renamed[str(x.get("key"))] = str(x.get("name"))
            elif dec == "reject":
                rejected.add(str(x.get("key")))
    before = ontology_version(db, base)
    keys = [str(d.get("key")) for d in _domains_doc(base).get("domains") or [] if isinstance(d, dict) and d.get("key")]
    old = _last_bump(db).get("keys")
    added = sorted(set(keys) - set(old)) if isinstance(old, list) else []
    removed = sorted(set(old) - set(keys)) if isinstance(old, list) else []
    after = bump_major(before) if added or removed else bump_version(before)     # 统一域增删升大版本（#2390）
    change = f"；统一域增 {'、'.join(added) or '—'}、删 {'、'.join(removed) or '—'}，升大版本" if added or removed else ""
    summary = (f"统一域复核关闭：{len(reviews)} 人复核，采纳 {counts['accept']}、改名 {counts['rename']}、"
               f"驳回 {counts['reject']}{change}；本体 {before or '—'} → {after}")
    detail = {"version": after, "reviewers": sorted(a for a, _ in reviews), "counts": counts, "summary": summary,
              "from": before, "renamed": [{"key": k, "name": v} for k, v in sorted(renamed.items())],
              "rejected": sorted(rejected), "keys": keys, "added": added, "removed": removed}
    return owner_gate.propose_ontology(db, sig, before, detail).id


# ---- 我的任务卡、页面、导出 ----

def tasks(db: Session, experts: list[str], base: Path | None = None) -> list[dict[str, Any]]:
    """全部认可卡和它该派给谁（assignee）；调用方按本人过滤。"""
    want = owners()
    out: list[dict[str, Any]] = []
    for (prod, dl), slots in sorted(pending_slots(db, base).items()):
        ref = slot_card_ref(prod, dl)
        out.append({"kind": SLOT_KIND, "ref_id": ref, "count": len(slots), "assignee": _assignee(want.get(prod, ""), ref, experts),
                    "title": f"{prod} {dl} 槽位认可：{len(slots)} 个待认可", "link": f"{LINK}?card={ref}"})
    sig, domains = domains_pending(base)
    for who in domain_reviewers(db, experts, base):
        out.append({"kind": DOMAIN_KIND, "ref_id": domain_card_ref(sig, who), "count": len(domains), "assignee": who,
                    "title": f"12 统一域复核：{len(domains)} 个域", "link": f"{LINK}?domains=1"})
    return out


def listing(db: Session, user: User, experts: list[str], base: Path | None = None) -> dict[str, Any]:
    """认可页：全部待认可槽位（按卡分组，标派给谁）和统一域复核。"""
    want = owners()
    cards = []
    for (prod, dl), slots in sorted(pending_slots(db, base).items()):
        ref = slot_card_ref(prod, dl)
        cards.append({"ref_id": ref, "product": prod, "deliverable": dl,
                      "assignee": _assignee(want.get(prod, ""), ref, experts),
                      "slots": [{k: s.get(k) for k in ("id", "chapter", "type", "query", "need", "required",
                                                       "checkpoint", "layer", "scope")} for s in slots]})
    sig, domains = domains_pending(base)
    return {"cards": cards, "slot_decisions": SLOT_DECISIONS, "domain_decisions": DOMAIN_DECISIONS,
            "domains": {"pending": bool(domains), "items": domains,
                        "reviewers": domain_reviewers(db, experts, base),
                        "mine": user.username in domain_reviewers(db, experts, base)}}


def export(db: Session) -> dict[str, Any]:
    """全部结论（按产品、槽位取最新一条；统一域按复核人列），给开发线 2 改 yaml 用。"""
    slots: dict[str, dict[str, dict[str, Any]]] = {}
    for actor, d in _details(db, SLOT_ACTION):
        for x in d.get("items") or []:
            slots.setdefault(str(d.get("product")), {})[str(x.get("id"))] = {**x, "by": actor}
    domains = [{"by": actor, "version": d.get("version"), "sig": d.get("sig"), "items": d.get("items")}
               for actor, d in _details(db, DOMAIN_ACTION)]
    return {"slots": {p: list(v.values()) for p, v in sorted(slots.items())}, "domains": domains}
