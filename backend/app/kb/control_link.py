"""六期 #744：条目自动挂控制项（确定性一步，不调模型）。

试用机知识健康全红的根因是条目 control_ids 全空（只有条目文件或人工能写）。这里按条目正文里引到的条款
（`citations.find`：《文件》第 N 条、标准号 + 条款号、自己依据文件的标题条号）查控制项映射
（knowledge/controls/mappings_v0.yaml，与 B19 同一份），命中的控制项写进 control_ids：

- 只补空的：已有 control_ids（条目文件或人工写的）不动；
- 只认映射表里有的“文件 + 条款”，整篇引用不挂（太宽）；条目主产品不是 GEN 时只留本产品的控制项；
- 每日 worker 在存知识健康快照前跑一次（幂等），运维命令 kb-control-link 可手动补跑；
- 审计只记计数，不记原文。经 Agent 按清单判断的挂接（引不到条款的条目）是下一步。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import KbItem, KbVersion
from . import citations, labels
from .items import CONTROL_IDS_MAX
from .conflict_rules import _CODE_YEAR, _PAREN

MAPPINGS_FILE = Path("knowledge") / "controls" / "mappings_v0.yaml"
_CODE_HEAD = re.compile(r"^((?:GB/T|GB/Z|GB|JR/T|GM/T|DL/T|YD/T|GA/T|GA)\s*\d+(?:\.\d+)?)")


def doc_key(name: str) -> str:
    """依据文件标识，与 conflict_rules.doc_keys 同一规则：标准号去年份，文件名去“中华人民共和国”和括号。"""
    name = name.strip()
    m = _CODE_HEAD.match(name)
    if m or citations._is_code(name):
        return "code:" + _CODE_YEAR.sub("", citations._norm_code(m.group(1) if m else name))
    return "doc:" + citations._norm_doc(_PAREN.sub("", name))


def _part(clause: str, code: bool) -> str:
    """映射表条款号转成 citations.find 的条号：标准条款 8.1.7.1 → 8-1-7-1，法规第 N 条写的是 N。"""
    return re.sub(r"[^a-z0-9]+", "-", clause.lower()) if code else clause.strip()


@lru_cache(maxsize=4)
def index(base: Path | None = None) -> dict[tuple[str, str], frozenset[str]]:
    """(文件标识, 条号) → 控制项编号集合。"""
    from ..products.config import catalog_dir

    doc = yaml.safe_load(((base or catalog_dir()) / MAPPINGS_FILE).read_text(encoding="utf-8")) or {}
    fws = {k: doc_key(str(v["name"])) for k, v in (doc.get("frameworks") or {}).items()}
    out: dict[tuple[str, str], set[str]] = {}
    for code, rows in (doc.get("mappings") or {}).items():
        for r in rows or []:
            key = fws.get(r["fw"])
            if key:
                out.setdefault((key, _part(str(r["clause"]), key.startswith("code:"))), set()).add(str(code).upper())
    return {k: frozenset(v) for k, v in out.items()}


def suggest(title: str, body: str, *, ref_document: str = "", ref_code: str = "", product: str = "GEN",
            base: Path | None = None) -> list[str]:
    """按引到的条款给出控制项编号（排序、至多 CONTROL_IDS_MAX 个）；引不到映射表里的条款返回空。"""
    idx = index(base)
    found: set[str] = set()
    for text in (title, body):
        for doc, _, part in citations.find(text or "", ref_document, ref_code):
            found |= idx.get((doc_key(doc), part), frozenset())
    if product and product != "GEN":
        found = {c for c in found if c.split(".", 1)[0] == product}
    return sorted(found)[:CONTROL_IDS_MAX]


def backfill(db: Session, *, base: Path | None = None, actor: str = "system") -> dict[str, int]:
    """给 control_ids 为空、有现行版本的条目补挂控制项；返回 {"scanned", "linked"}。会提交。"""
    rows = db.execute(select(KbItem, KbVersion).join(KbVersion, KbVersion.id == KbItem.current_version_id)
                      .where(KbItem.retired.is_(False))).all()
    scanned = linked = 0
    for item, v in rows:
        if item.control_ids:
            continue
        scanned += 1
        ids = suggest(v.title, v.body, ref_document=v.ref_document, ref_code=v.ref_code, product=item.product,
                      base=base)
        if ids:
            item.control_ids = ids
            labels.sync(db, item, source="auto")
            linked += 1
    if linked:
        audit.record(db, actor=actor, action="kb.control_link", result="allowed", scanned=scanned, linked=linked)
    db.commit()
    return {"scanned": scanned, "linked": linked}
