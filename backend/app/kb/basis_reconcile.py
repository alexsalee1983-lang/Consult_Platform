"""五期 B31：依据变更比对收尾——季度人工清单与自动检测对一次账，对上后停用人工清单。

python -m app.cli kb-basis-reconcile <清单.csv> [--date YYYY-MM-DD]

把最近一次季度官网核对清单（B5 格式）当“答案”，逐行看自动检测能不能发现同样的变化：
- 时效变更：B26 法规生命周期（按施行日、废止日、替代关系、同一文件新版本）当天会切到同样的状态；
- 版本不同：库里已有清单版本的条目（B26 同一文件新版本规则会把旧的标已被替代），或缺口池里已有这份文件（B25 采集）；
- 库内没有：缺口池里已有这份文件（B25 外部变化、栏目页解析、定时巡检）；
- 待复核：清单对上的那份文件 B26 也会切换状态（受影响清单会列出同时引用它的条目），或条目有草稿（B26 同样转人工）。
发现不了的列为漏项并写明原因；漏项为 0 即“对账一致”，之后不再每季度手工产出清单（运维手册第一节）。
只读：不改条目、不登记缺口，不联网、不调模型；审计只记行数和计数，不记文件名称。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import KbGap, KbVersion
from . import basis_change as bc
from . import meta
from . import reg_lifecycle as rl


@dataclass
class Line:
    line: int
    title: str
    code: str
    kind: str
    covered: bool
    by: str = ""            # 由哪路自动检测发现
    reason: str = ""        # 漏项原因

    def to_json(self) -> dict:
        return {**self.__dict__, "kind_name": bc.KIND_NAMES[self.kind]}


@dataclass
class Result:
    day: date
    rows: int = 0
    lines: list[Line] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    @property
    def missed(self) -> list[Line]:
        return [x for x in self.lines if not x.covered]

    @property
    def consistent(self) -> bool:
        return not self.missed

    def counts(self) -> dict[str, int]:
        return {"rows": self.rows, "checked": len(self.lines), "covered": len(self.lines) - len(self.missed),
                "missed": len(self.missed)}


def _gap_has(gaps: list[str], row: bc.Row) -> bool:
    names = {bc.norm(x) for x in (row.title, row.code) if x}
    return any(n and (n == g or n in g) for g in gaps for n in names)


def reconcile(db: Session, data: bytes, today: date, *, actor: str = "platform") -> Result:
    rows, skipped = bc.read_rows(data)
    basis = bc._basis_versions(db)
    by_doc = {i.doc_id: (i, v) for i, v in basis}
    plan, _, review = rl._plan(basis, today)
    open_drafts = set(db.scalars(select(KbVersion.item_id).where(KbVersion.status.in_(("draft", "in_review")))))
    gaps = [bc.norm(k) for k in db.scalars(select(KbGap.gap_key))]
    res = Result(day=today, rows=len(rows), skipped=skipped)
    by_line = {r.line: r for r in rows}
    for fd in bc.compare(db, rows):
        if fd.kind == bc.UNCHANGED:
            continue
        row = by_line[fd.line]
        x = Line(fd.line, fd.title, fd.code, fd.kind, covered=False)
        res.lines.append(x)
        if fd.kind == bc.KIND_STATUS:
            bad = [d for d in fd.doc_ids if plan.get(by_doc[d][0].id, ("",))[0] != row.status]
            x.covered, x.by = not bad, "B26 法规生命周期"
            if bad:
                x.reason = "、".join(_why(by_doc[d][1], row, review.get(by_doc[d][0].id)) + f"（{d}）" for d in bad)
        elif fd.kind == bc.REVISED:
            keys = {rl.doc_key(by_doc[d][1]) for d in fd.doc_ids} - {""}
            have = [v for _, v in basis if rl.doc_key(v) in keys
                    and rl.version_tag(v) == rl.version_tag(rl.KbVersion(ref_version=row.version))]
            if have:
                x.covered, x.by = True, "B26 同一文件新版本"
            elif _gap_has(gaps, row):
                x.covered, x.by = True, "B25 缺口池"
            else:
                x.reason = "新版本既没入库也没进缺口池：采集源（栏目页、定时巡检）没覆盖这份文件"
        elif fd.kind == bc.NEW:
            x.covered, x.by = _gap_has(gaps, row), "B25 缺口池"
            if not x.covered:
                x.reason = "缺口池里没有这份文件：采集源（栏目页、定时巡检）没覆盖"
        else:                                                   # 待复核
            drafts = [d for d in fd.doc_ids if by_doc.get(d) and by_doc[d][0].id in open_drafts]
            own = [i for i, v in basis if bc._exact(row, v)]
            if drafts or any(plan.get(i.id, ("",))[0] == row.status for i in own):
                x.covered, x.by = True, "B26 受影响清单"
            else:
                x.reason = "清单上这份文件的状态变化自动检测发现不了（库里没有它的单独条目或没写废止日）"
    audit.record(db, actor=actor, action="kb.basis_reconcile", result="allowed", day=today.isoformat(),
                 counts=res.counts(), rule="basis-reconcile", missed_lines=[x.line for x in res.missed][:200])
    return res


def _why(v: KbVersion, row: bc.Row, review: str | None) -> str:
    if review == rl.VERSIONS:
        return "多版本并存、先后判断不了"
    if row.status in ("repealed", "superseded") and not v.repeal_date:
        return "库里没写废止日，也没有写了替代关系的新文件"
    if row.status == "current" and v.ref_status == "upcoming":
        return "施行日晚于对账日或没写"
    return f"自动检测得到的状态不是“{meta.REF_STATUSES.get(row.status, row.status)}”"


def format_result(r: Result) -> str:
    c = r.counts()
    head = (f"依据变更对账 {r.day.isoformat()}：清单 {c['rows']} 行，有变化 {c['checked']} 行，"
            f"自动检测覆盖 {c['covered']}，漏项 {c['missed']}——" + ("对账一致，可停用季度人工清单" if r.consistent
                                                              else "补齐漏项规则或数据后再对"))
    lines = [head]
    for x in r.lines:
        mark = f"已覆盖（{x.by}）" if x.covered else f"漏项：{x.reason}"
        lines.append(f"  第 {x.line} 行 {x.code or x.title}  {bc.KIND_NAMES[x.kind]}  {mark}")
    return "\n".join(lines)
