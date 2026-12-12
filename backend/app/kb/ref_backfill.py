"""缺文号依据原文批量处理（六期 #1295，负责人 2026-12-12 拍板 #1288“全部按建议”）。

python -m app.cli kb-ref-backfill <1288_条目处理清单.csv> --as <知识管理员> [--dry-run]

清单由开发线 2 在资料仓 `exports/1288_条目处理清单.csv` 给出（列：doc_id, category, disposition, ref_code,
actual_title, version_label），按 disposition 逐条处理，只动“在审”的依据原文，可复跑（已处理的计为不变）：

- 补号（保留）：原件明示的文号写进 ref_code；依据文件名记成发布机关名的（如“中国民用航空局”）更正为原件实际名称。
- 保留：法律按规则例外文号可空（prereview.ref_code_ok）；清单给了版本标识且库里为空的补进 ref_version。
- 上面两类改完后重跑依据原文程序规则初审（prereview.src_run rerun）：全过的按负责人同意由平台自动发布，
  每批按统计抽样量抽检（autopublish.sample_batch，开启时交知识审核 Agent 抽检，拿不准转人工）；
  自动发布暂停（抽检超标、开关关闭、对比评测未达标）时只留初审意见，转专家成批认可。没过的照旧留人看。
- 保留·参考：征求意见稿由来源分级判为参考资料（authority._REFERENCE），不作现行依据，这里只计数不改。
- 下线：走现有下线流程 review.retire（须知识管理员，逐条留审计）。
- 审计 kb.ref_backfill 只记计数，不记正文、文号和标题。
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import KbItem, KbVersion, User
from . import autopublish, prereview
from . import review as rv

FIX, KEEP, REFERENCE, RETIRE = "补号（保留）", "保留", "保留·参考", "下线"
DISPOSITIONS = (FIX, KEEP, REFERENCE, RETIRE)
COLUMNS = ("doc_id", "disposition")
COMMENT = "平台初审（依据原文，程序规则）：补文号或依据字段后重跑未见问题，按负责人 2026-12-12 同意（#1288）自动发布并抽检"
RETIRE_REASON = "#1288 非依据或与安全无关，负责人 2026-12-12 同意下线"
LABELS = {
    "ref_code": "补文号", "ref_document": "更正依据文件名", "ref_version": "补版本标识",
    "law_exempt": "法律文号可空", "law_no_version": "法律缺版本标识（仍留人看）",
    "published": "初审通过自动发布", "passed_held": "初审通过、自动发布暂停（转专家成批认可）",
    "flagged": "初审仍有问题（留人看）", "reference": "标参考（征求意见稿等，不改）",
    "retire": "下线", "already_retired": "已下线", "retire_denied": "下线须知识管理员（未动）",
    "not_in_review": "不在审（已发布或已处理，未动）", "missing": "库里找不到", "unchanged": "不变",
    "bad_row": "清单行不认识",
}
_AGENCY = re.compile(r"(局|部|委员会|委|会|协会|中心|办公室|院|署|厅|政府网)$")
_DOC_TAIL = re.compile(r"(_|--| - ).*$")


class PlanError(ValueError):
    pass


@dataclass
class Row:
    doc_id: str
    disposition: str
    ref_code: str = ""
    actual_title: str = ""
    version_label: str = ""


@dataclass
class Report:
    counts: Counter = field(default_factory=Counter)
    sampled: list[str] = field(default_factory=list)
    suspended: str = ""

    def lines(self) -> list[str]:
        return [f"{LABELS[k]} {n}" for k, n in self.counts.items() if n]


def read_plan(data: bytes) -> list[Row]:
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise PlanError(f"清单缺列：{', '.join(missing)}")
    return [Row(doc_id=(r.get("doc_id") or "").strip(), disposition=(r.get("disposition") or "").strip(),
                ref_code=(r.get("ref_code") or "").strip(), actual_title=(r.get("actual_title") or "").strip(),
                version_label=(r.get("version_label") or "").strip()) for r in reader]


def agency_name(name: str) -> bool:
    """依据文件名其实是发布机关名（没有书名号、以机关后缀结尾），或为空。"""
    name = (name or "").strip()
    return not name or ("《" not in name and len(name) <= 20 and bool(_AGENCY.search(name)))


def clean_title(title: str) -> str:
    """原件实际名称去掉网站后缀（“_中央网络安全和信息化委员会办公室”“ - 某某网站”）、前置机关名和末尾括注。"""
    parts = _DOC_TAIL.sub("", (title or "").strip()).split()
    while len(parts) > 1 and (agency_name(parts[0]) or parts[0] in ("法律", "行政法规")):
        parts = parts[1:]
    t = " ".join(parts)
    t = re.sub(r"[（(][^）)]*[）)]$", "", t).strip()
    return t[:200]


def _changes(v: KbVersion, row: Row) -> dict[str, str]:
    out: dict[str, str] = {}
    if row.disposition == FIX and row.ref_code and (v.ref_code or "").strip() != row.ref_code:
        out["ref_code"] = row.ref_code[:100]
    title = clean_title(row.actual_title)
    if title and title != v.ref_document and agency_name(v.ref_document):
        out["ref_document"] = title
    if row.version_label and not (v.ref_version or "").strip():
        out["ref_version"] = row.version_label[:64]
    return out


def _needs_rerun(v: KbVersion) -> bool:
    r = prereview._reviewed(v)
    return r is None or "ref_code" in ((r.findings or {}).get("rules_failed") or [])


def run(db: Session, user: User, rows: list[Row], apply: bool) -> Report:
    rv.require_knowledge(db, user)
    rep = Report(suspended=autopublish.suspended(db))
    passed: list[KbVersion] = []
    for row in rows:
        c = rep.counts
        if row.disposition not in DISPOSITIONS or not row.doc_id:
            c["bad_row"] += 1
            continue
        item = db.scalar(select(KbItem).where(KbItem.doc_id == row.doc_id))
        if item is None:
            c["missing"] += 1
            continue
        if row.disposition == REFERENCE:
            c["reference"] += 1
            continue
        if row.disposition == RETIRE:
            if item.retired:
                c["already_retired"] += 1
            elif not apply:
                c["retire"] += 1
            else:
                try:
                    rv.retire(db, user, item, RETIRE_REASON)
                    c["retire"] += 1
                except rv.ReviewError:
                    c["retire_denied"] += 1
            continue
        v = item.versions[-1] if item.versions else None
        if v is None or v.status != "in_review" or v.item.doc_type != "SRC":
            c["not_in_review"] += 1
            continue
        fields = _changes(v, row)
        for k in fields:
            c[k] += 1
        doc, ver, code = fields.get("ref_document", v.ref_document), fields.get("ref_version", v.ref_version), \
            fields.get("ref_code", v.ref_code)
        if not (code or "").strip() and prereview.is_law(doc):
            c["law_exempt" if (ver or "").strip() else "law_no_version"] += 1
        if not fields and not _needs_rerun(v):
            c["unchanged"] += 1
            continue
        if not apply:
            continue
        for k, val in fields.items():
            setattr(v, k, val)
        db.commit()
        failed = prereview.src_run(db, v, rerun=True)
        if failed is None:
            c["not_in_review"] += 1
        elif failed:
            c["flagged"] += 1
        elif rep.suspended:
            c["passed_held"] += 1
        else:
            passed.append(v)
    for v in passed:
        try:
            autopublish._auto_publish(db, user, v, comment=COMMENT)
            rep.counts["published"] += 1
        except rv.ReviewError:
            db.rollback()
            rep.counts["flagged"] += 1
    published = [v for v in passed if v.status != "in_review"]
    if published:
        rep.sampled = autopublish.sample_batch(db, user.username, published)
    if apply:
        audit.record(db, actor=user.username, action="kb.ref_backfill", result="allowed", rows=len(rows),
                     sampled=len(rep.sampled), suspended=bool(rep.suspended), counts=dict(rep.counts))
    return rep
