"""六期 B48②：顾问对话里检索落空 / 命中 ⛔ 槽位，自动记缺口进缺口池（来源“顾问对话”，docs/知识健康口径v3.3.md 第七节）。

- 触发（对话工具调用 app/agents/chat_tools.py 的 runner 挂钩，不打扰顾问、不改工具结果）：
  ① kb.search 检索不到条目：检索词按字二元组对本项目产品的非可用方法、实践槽位（槽位名、检查点、章节标题）；
  ② basis.lookup 查不到依据：限定文件或检索词对本项目非可用依据条款的框架（缺口键同 B70 对账 basis_key）；
  ③ help.gaps 查缺口：本项目 ⛔ 章（不能写）里的非可用方法、实践槽位即“命中 ⛔ 槽位”。
- 缺口键与对账同一口径（reconcile.slot_key / basis_key），同槽合并为一条缺口；事件编号是项目 id 的哈希（chat-…），
  同项目同槽只算一次，知识侧看不到项目代号。对不上槽位的不记：缺口池不存原文，没有键可记。
- 一次最多记 MAX_KEYS 个键。纯程序、不调模型；审计只记计数，不记检索词。
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import KbGap, Project
from . import acquisition as acq
from . import gap_loop, gap_pool, reconcile

KIND = "chat"
MAX_KEYS = 3
MIN_OVERLAP = 2
TOOLS = ("kb.search", "basis.lookup", "help.gaps")


def event_ref(p: Project) -> str:
    return "chat-" + hashlib.sha256(f"project:{p.id}".encode()).hexdigest()[:12]


def _grams(text: str) -> set[str]:
    chars = [c for c in str(text or "").lower() if c.isalnum()]
    return {a + b for a, b in zip(chars, chars[1:])} | set(re.findall(r"[a-z0-9]{2,}", str(text or "").lower()))


def _norm(s: str) -> str:
    return re.sub(r"[\s/_\-:：]", "", str(s or "")).lower()


def _candidates(tool: str, args: dict[str, Any], result: dict[str, Any], run: dict[str, Any], product: str,
                frameworks: dict[str, Any]) -> list[tuple[str, str]]:
    """（缺口键，层）。"""
    out: list[tuple[str, str]] = []
    if tool == "help.gaps":
        want = str(args.get("chapter") or "").strip()
        for ch in run["chapter_list"]:
            if ch["status"] != "blocked" or (want and want not in ch["chapter"] and want not in str(ch.get("title"))):
                continue
            out += [(reconcile.slot_key(product, s["slot"]), s["layer"]) for s in ch["slots"]
                    if s["layer"] != "依据" and s["state"] != "ok"]
        return out
    if result.get("items"):
        return []
    q = _grams(str(args.get("query") or "")[:200])
    doc = _norm(str(args.get("ref_document") or "")[:100])
    scored: list[tuple[int, str, str]] = []
    for ch in run["chapter_list"]:
        if ch["status"] == "grey":
            continue
        for s in ch["slots"]:
            if s["state"] == "ok":
                continue
            if tool == "basis.lookup" and s["layer"] == "依据":
                for c in s.get("clauses", []):
                    if c["state"] == "ok":
                        continue
                    key = reconcile.basis_key(c["fw"], frameworks)
                    names = _norm(c["fw"]) + "|" + _norm(key)
                    if doc and doc in names:
                        scored.append((99, key, "依据"))
                    elif (n := len(q & _grams(f"{c['fw']} {key}"))) >= MIN_OVERLAP:
                        scored.append((n, key, "依据"))
            elif tool == "kb.search" and s["layer"] != "依据":
                n = len(q & _grams(f"{s.get('title', '')} {s.get('checkpoint', '')} {ch.get('title', '')}"))
                if n >= MIN_OVERLAP:
                    scored.append((n, reconcile.slot_key(product, s["slot"]), s["layer"]))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [(k, layer) for _, k, layer in scored]


def note(db: Session, p: Project | None, tool: str, args: dict[str, Any], result: dict[str, Any],
         actor: str = "platform") -> int:
    """记缺口；返回本次新记的信号数（同项目同槽已记过的不算）。"""
    if p is None or tool not in TOOLS or not isinstance(result, dict) or result.get("error"):
        return 0
    if tool != "help.gaps" and result.get("items"):      # 检索到了：不对账
        return 0
    from ..project import kb_writable

    eng = reconcile.Engine(db)
    product, run = kb_writable._run(db, p, eng)
    if not run:
        return 0
    keys: dict[str, str] = {}
    for k, layer in _candidates(tool, args, result, run, product, getattr(eng, "frameworks", {}) or {}):
        if len(keys) >= MAX_KEYS:
            break
        keys.setdefault(k, layer)
    if not keys:
        return 0
    ref = event_ref(p)
    seen = {g.gap_key for g in db.scalars(select(KbGap).where(KbGap.gap_key.in_(list(keys)), KbGap.status == "open"))
            if ref in (g.events or [])}
    todo = {k: v for k, v in keys.items() if k not in seen}
    if todo:
        gap_pool.record(db, [acq.Signal(k, KIND, ref, impact=1) for k in todo])
        gap_loop._set_need(db, {k: gap_loop.need_of_layer(k, layer) for k, layer in todo.items()})
    new = len(todo)
    audit.record(db, actor=actor, action="kb.chat_gap", result="allowed", project_code=p.code, tool=tool,
                 gaps=len(keys), new=new)
    return new
