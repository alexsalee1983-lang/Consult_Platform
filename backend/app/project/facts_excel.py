"""六期 issue 1687 第 5 项：导出项目全景（演示 v10 3333「导出项目全景」）与经统一导入导回。

- 导出：沿用交给客户的 Excel 版式（client_excel.build），一行一个全景字段，分维度一页；隐藏编号 = 字段键@修订号，
  “回答”列预填当前值；合同要点基线（只读维度、关口锁定的键）标只读，导回时这几列不写回（改动走变更登记册）。
  文件不保存；审计 facts.export 只记条数与条目哈希（红线 4）。
- 导回（unified_import 调用）：按隐藏编号对位，只列改过的格（清空的格不算改动）：
  matched 可写回；readonly 只读列改了，不写回；conflict 导出后平台里又改过（修订号对不上），不写回，请重新导出核对。
- 写回只写接受的 matched 项，逐项经 facts.save（If-Match = 导出时修订号、来源 = 回收件，留修订、过机密级检测）。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..core import audit
from ..models import Project, User
from . import client_excel as ce
from . import facts

KIND, PACK, SEP = "panorama", "PF", "@"
FOOTER = ("项目全景：在“回答”列核对或改值；标“只读”的合同要点基线行改了也不会写回，改动走变更登记册。",
          "改好后回平台：回收 › 统一导入，按隐藏编号逐项对位，逐项接受后写回。")
HINTS = {"readonly": facts.READONLY, "conflict": "导出后平台里已改过这一项，未写回：请重新导出后再核对"}


def items(db: Session, project: Project) -> list[ce.Item]:
    from . import gate0
    locked = set(gate0.locked_keys(db, project))
    out: list[ce.Item] = []
    for d in facts.view(db, project)["dimensions"]:
        for f in d["fields"]:
            ro = bool(f["readonly"] or f["key"] in locked)
            out.append(ce.Item(code=f"{f['key']}{SEP}{f['revision']}", domain=d["name"], text=f["label"],
                               hint=f"只读：{facts.READONLY}" if ro else f"状态：{f['status_name']}",
                               required=False, value=f["value"] or "", locked=ro))
    return out


def export(db: Session, user: User, project: Project) -> tuple[str, bytes]:
    its = items(db, project)
    data = ce.build(KIND, PACK, project.code, its, footer=FOOTER)
    audit.record(db, actor=user.username, action="facts.export", result="ok", project_code=project.code,
                 items=len(its), items_hash=ce.items_hash(its)[:16])
    db.commit()
    return f"{project.code}-项目全景.xlsx", data


def preview(db: Session, project: Project, data: bytes) -> list[dict[str, Any]]:
    cur = items(db, project)
    by_key = {it.code.rsplit(SEP, 1)[0]: it for it in cur}
    rb = ce.read_back(data, cur)
    out: list[dict[str, Any]] = []
    rows = [(a["code"], a["value"], "") for a in rb.answers] + [(a["code"], a["value"], "conflict") for a in rb.added]
    for code, value, mark in rows:
        key, _, rev = code.rpartition(SEP)
        it = by_key.get(key)
        new = (value or "").strip()
        if it is None or not rev.isdigit() or not new or new == it.value:
            continue
        status = "readonly" if it.locked else (mark or "matched")
        out.append({"id": key, "where": f"{it.domain} › {it.text}", "old": it.value, "new": new,
                    "revision": int(rev), "source": "项目全景导出", "status": status, "hint": HINTS.get(status, "")})
    return out


def apply(db: Session, user: User, project: Project, data: bytes, batch: str, accept: list[str],
          reject: list[str]) -> dict[str, Any]:
    acc = set(accept) - set(reject)
    changed: list[str] = []
    skipped: list[dict[str, str]] = []
    for x in preview(db, project, data):
        if x["id"] not in acc:
            continue
        if x["status"] != "matched":
            skipped.append({"id": x["id"], "reason": x["hint"]})
            continue
        try:
            facts.save(db, user, project, x["id"], str(x["revision"]), x["new"], None, "return", f"统一导入 {batch}")
            changed.append(x["id"])
        except facts.FactsError as e:
            db.rollback()
            d = e.detail
            skipped.append({"id": x["id"], "reason": d if isinstance(d, str) else str((d or {}).get("summary")
                                                                                    or (d or {}).get("message") or "")})
    return {"target": "项目全景", "changed": changed, "skipped": skipped, "review": None, "review_note": ""}
