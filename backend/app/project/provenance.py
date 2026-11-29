"""五期 B30：段落级溯源。交付件每段（空行分段，含组件按页改稿、Word / PPT 传回写回的段落）记来源：
知识条目编号 + 写入时依据的版本、项目事实（证据编号）、模型推断、Agent 生成 / 顾问手写。

- 不建表、不加迁移：写入时算好存进本版本 sources["blocks"]（见 deliverables.write_section），版本只追加，追溯靠它；
  B30 之前写入的版本没有 blocks，读时按该版本的写入人现场补算（知识版本未知，记 None）。
- 继承：新版本里与上一版逐字相同的段落沿用上一版的来源（含知识版本——签署锁定版本 A21 据此取依据版本）；
  顾问保存时与上一版 Agent 段落相近（去掉来源标注后相似度 ≥ SIMILAR）的算“Agent 生成（顾问改过）”；
  写稿助手插入的内容由前端随保存带上（assist_inserted，只用来比对、不存原文），逐字相同算 Agent 生成，
  被包含或相近算顾问改过。其余段落：Agent 写入算 Agent 生成，顾问保存算顾问手写。
- 导出不读 blocks：来源只在审阅页按段查看，正文与导出不变（导出的来源仍只进脚注 / 附注和 A43 隐藏编号）。
段落原文属于项目区内容，不进审计和日志；blocks 里只存哈希和编号。
"""
from __future__ import annotations

import difflib
import hashlib
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..kb import refs as kb_refs_svc
from ..models import KbVersion, SectionVersion

_SPLIT = re.compile(r"\n[ \t]*\n+")
_EVIDENCE = re.compile(r"\[((?:I|D|O|S)-\d{2,4}(?:-\d{1,3})?)\]")
_INFERRED = re.compile(r"\[(?:推断|模型推断)\]")
_ANY_MARK = re.compile(r"\[[^\[\]\n]{1,80}\]")
SIMILAR = 0.6                    # 去掉来源标注后的相似度阈值：达到即算同一段改过
MIN_CONTAINED = 20               # 插入内容被包含在段落里才算的最短字数
MAX_PAIRS = 2500                 # 相近比对的段落对上限，超出只做逐字比对
MAX_INSERTED_CHARS = 20_000      # 一次保存随带的写稿助手插入内容，每段上限
MAX_INSERTED = 50
ORIGIN_NAMES = {"agent": "Agent 生成", "manual": "顾问手写"}


def split_blocks(body: str) -> list[str]:
    return [b.strip() for b in _SPLIT.split((body or "").strip()) if b.strip()]


def _sha(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def _plain(text: str) -> str:
    return _ANY_MARK.sub("", text).strip()


def _similar(a: str, b: str) -> bool:
    pa, pb = _plain(a), _plain(b)
    if not pa or not pb:
        return False
    m = difflib.SequenceMatcher(None, pa, pb, autojunk=False)
    return m.real_quick_ratio() >= SIMILAR and m.quick_ratio() >= SIMILAR and m.ratio() >= SIMILAR


def _facts(text: str) -> list[str]:
    return list(dict.fromkeys(m.group(1) for m in _EVIDENCE.finditer(text)))


def _kb_versions(db: Session, refs: list[str]) -> dict[str, dict]:
    """编号 → {doc_id, version, found}：现行版本号（解析不到或下线的 found=False、version=None）。"""
    resolved = kb_refs_svc.resolve(db, refs) if refs else {}
    vids = {r.current_version_id for r in resolved.values() if r.usable}
    nums = dict(db.execute(select(KbVersion.id, KbVersion.version).where(KbVersion.id.in_(vids))).tuples().all()) \
        if vids else {}
    out = {}
    for ref in refs:
        r = resolved.get(ref)
        ok = bool(r and r.usable)
        vid = r.current_version_id if r is not None and ok else None
        out[ref] = {"doc_id": r.doc_id if r else ref, "version": nums.get(vid) if vid is not None else None, "found": ok}
    return out


def _block(i: int, text: str, origin: str, kb: list[dict], *, edited: bool = False, via: str = "") -> dict:
    return {"i": i, "sha": _sha(text), "origin": origin, "edited": edited, "via": via, "kb": kb,
            "facts": _facts(text), "inferred": bool(_INFERRED.search(text))}


def build(db: Session | None, body: str, *, agent_code: str = "", previous: SectionVersion | None = None,
          inserted: list[str] | None = None) -> list[dict]:
    """本版本正文的逐段来源。db 为 None 时不查知识版本（旧版本补算用）。"""
    texts = split_blocks(body)
    prev_texts = split_blocks(previous.body) if previous is not None else []
    prev_blocks = blocks_of(previous) if previous is not None else []
    prev_by_sha = {b["sha"]: b for b in prev_blocks}
    # 候选：上一版各段（带来源）+ 写稿助手插入的各段（Agent 生成）
    cands: list[tuple[str, dict]] = [(t, b) for t, b in zip(prev_texts, prev_blocks)]
    ins_blocks = [t for s in (inserted or []) for t in split_blocks(s)]
    ins_sha = {_sha(t) for t in ins_blocks}
    all_refs = list(dict.fromkeys(r for t in texts for r in kb_refs_svc.extract_refs(t)))
    current = _kb_versions(db, all_refs) if db is not None else \
        {r: {"doc_id": r, "version": None, "found": False} for r in all_refs}
    used: set[int] = set()
    pairs = len(texts) * (len(cands) + len(ins_blocks))
    out: list[dict] = []
    for i, text in enumerate(texts):
        sha = _sha(text)
        old = prev_by_sha.get(sha)
        if old is not None:                                  # 逐字相同：整段沿用
            out.append({**old, "i": i})
            continue
        refs = kb_refs_svc.extract_refs(text)
        origin, edited, via, base = ("agent" if agent_code else "manual"), False, "", None
        if not agent_code:
            if sha in ins_sha:
                origin, via = "agent", "assist"
            else:
                hit = next((t for t in ins_blocks if len(t) >= MIN_CONTAINED and t in text), None)
                if hit is None and pairs <= MAX_PAIRS:
                    hit = next((t for t in ins_blocks if _similar(t, text)), None)
                if hit is not None:
                    origin, edited, via = "agent", True, "assist"
                elif pairs <= MAX_PAIRS:
                    j = next((j for j, (t, b) in enumerate(cands) if j not in used and b["origin"] == "agent"
                              and _similar(t, text)), None)
                    if j is not None:
                        used.add(j)
                        base = cands[j][1]
                        origin, edited, via = "agent", True, base.get("via", "")
        kept = {k["ref"]: k for k in (base or {}).get("kb", [])}
        kb = [kept.get(r) or {"ref": r, **current[r]} for r in refs]
        out.append(_block(i, text, origin, kb, edited=edited, via=via))
    return out


def blocks_of(v: SectionVersion) -> list[dict]:
    """版本的逐段来源：写入时存的；B30 之前的版本现场补算（按写入人，知识版本未知）。"""
    stored = (v.sources or {}).get("blocks") if isinstance(v.sources, dict) else None
    if isinstance(stored, list):
        return stored
    found = {k.get("ref"): k for k in (v.sources or {}).get("knowledge", [])} if isinstance(v.sources, dict) else {}
    out = []
    for i, text in enumerate(split_blocks(v.body)):
        kb = [{"ref": r, "doc_id": found.get(r, {}).get("doc_id", r), "version": None,
               "found": bool(found.get(r, {}).get("found"))} for r in kb_refs_svc.extract_refs(text)]
        out.append(_block(i, text, "agent" if v.agent_code else "manual", kb))
    return out


def labels(b: dict) -> list[str]:
    out = []
    for k in b.get("kb", []):
        name = k.get("doc_id") or k.get("ref", "")
        if k.get("found") is False:
            out.append(f"{name}（核对不上）")
        else:
            out.append(f"{name} v{k['version']}" if k.get("version") else name)
    out += [f"项目事实 {f}" for f in b.get("facts", [])]
    if b.get("inferred"):
        out.append("模型推断")
    name = ORIGIN_NAMES.get(b.get("origin", ""), "")
    out.append(f"{name}（顾问改过）" if b.get("edited") and b.get("origin") == "agent" else name)
    return out


def for_review(v: SectionVersion) -> list[dict[str, Any]]:
    """审阅页按段查看：段落原文 + 来源标签（项目成员可见，与正文同权限）。"""
    texts = split_blocks(v.body)
    return [{**b, "text": texts[b["i"]] if b["i"] < len(texts) else "", "labels": labels(b)} for b in blocks_of(v)]
