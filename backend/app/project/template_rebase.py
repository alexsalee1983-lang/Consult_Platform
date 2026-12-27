"""六期 A213（#1500；调研与数据同步优化方案 6.3“项目怎么拿到新版”，总成 v3.2 交付管理 › 交付件）：项目侧模板升版。

- 只记版本号，不存副本：Word 导出时审计 deliverable.export 记 template_version（所用公司模板版本号），
  按新版重套时记 template.project.rebase（from_version / to_version）；本交付件“所用版本”= 两者中最近的一条。
  不新建表、无迁移（与外发登记同样从审计读，client_files.py）。
- 角标：所用版本 < 当前生效版即“有新版 vN”，附逐部位差异（doc_templates.compare 同一比对）。
  从未导出过的交付件不出角标：生成时直接用生效版（export._load_template）；新立项同理。
- 锁定：已签（status = signed）或已导入客户意见（视为已外发）只提示“走更正或变更”，重套拒绝。
- 按新版重套（仅本项目项目经理）：壳（页面设置、页眉、页脚、样式）直接套，只把所用版本号改为新版；
  模板正文与基线文字变了的，标题出现在变化行里的章标“需更新”（loops.on_upstream_change，读时比对，不建依赖图），
  不改正文、不调用模型。
- 客户模板不受公司升版影响：项目上传了客户模板时不出角标。
- issue 2048：all 列全部交付件所用模板名与版本（模板版本表），不论有无新版。
- 审计只记版本号与计数，不记模板或正文文字。
"""
from __future__ import annotations

import io
import json
from typing import Any

from docx import Document
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.errors import ServiceError
from ..core.permissions import is_manager, require_manager
from ..models import AuditLog, Deliverable, Project, User
from ..services import storage
from . import doc_templates as tpl
from .loops import on_upstream_change

EXPORT_ACTION = "deliverable.export"
REBASE_ACTION = "template.project.rebase"
SENT_ACTION = "deliverable.client_comments"     # 已导入客户意见 = 已外发
CONTENT_PART = "封面与正文"
LOCK_HINT = "不重套；如需按新版出文件，请走更正或变更"


class RebaseError(ServiceError):
    pass


def _active() -> int | None:
    if not storage.enabled():
        return None
    v = next((x for x in tpl._index() if x["status"] == tpl.ACTIVE), None)
    return v["id"] if v else None


def _client_in_use(p: Project) -> bool:
    if not storage.enabled() or p.tier == "strict":
        return False
    return storage.stat("project", tpl._client_keys(p)[0]) is not None


def _events(db: Session, p: Project) -> tuple[dict[str, int], set[str]]:
    """(各交付件所用公司模板版本号, 已外发的交付件编号)，按审计顺序读，后者覆盖前者。"""
    rows = db.scalars(select(AuditLog).where(AuditLog.project_code == p.code, AuditLog.result == "allowed",
                                             AuditLog.action.in_((EXPORT_ACTION, REBASE_ACTION, SENT_ACTION)))
                      .order_by(AuditLog.id)).all()
    used: dict[str, int] = {}
    sent: set[str] = set()
    for x in rows:
        try:
            d = json.loads(x.detail or "{}")
        except ValueError:
            continue
        code = str(d.get("deliverable", ""))
        if not code:
            continue
        if x.action == SENT_ACTION:
            sent.add(code)
            continue
        v = d.get("to_version") if x.action == REBASE_ACTION else d.get("template_version")
        if v is None and x.action == EXPORT_ACTION:
            v = tpl.template_version(str(d.get("template", "")))
        if isinstance(v, int):
            used[code] = v
    return used, sent


def _lock(d: Deliverable, sent: set[str]) -> str:
    if d.status == "signed":
        return "已签"
    return "已外发" if d.code in sent else ""


def _parts(vid: int, cache: dict[int, dict[str, str]]) -> dict[str, str]:
    if vid not in cache:
        try:
            cache[vid] = tpl._parts(Document(io.BytesIO(tpl.company_bytes(vid))))
        except Exception:                      # 旧版文件读不到：按全部改动处理，不让角标接口 500
            cache[vid] = {}
    return cache[vid]


def _diff(old: dict[str, str], new: dict[str, str]) -> list[dict[str, Any]]:
    return [{"part": k, "layout": k in tpl.LAYOUT_PARTS, "diff": tpl._diff(old.get(k), val)}
            for k, val in new.items() if old.get(k) != val]


def updates(db: Session, user: User, p: Project) -> dict[str, Any]:
    client = _client_in_use(p)
    latest = None if client else _active()
    used, sent = _events(db, p)
    out: dict[str, Any] = {"client_template": client, "latest": latest,
                           "can_rebase": is_manager(db, p, user), "items": [],
                           "all": [_used_row(d, client, latest, used.get(d.code)) for d in p.deliverables]}
    if latest is None:
        return out
    cache: dict[int, dict[str, str]] = {}
    for d in p.deliverables:
        v = used.get(d.code)
        if v is None or v >= latest:
            continue
        why = _lock(d, sent)
        out["items"].append({"code": d.code, "title": d.title, "used": v, "latest": latest,
                             "label": f"有新版 v{latest}", "locked": bool(why), "lock_reason": why,
                             "hint": f"{why}，{LOCK_HINT}" if why else "",
                             "diff": _diff(_parts(v, cache), _parts(latest, cache))})
    return out


def _used_row(d: Deliverable, client: bool, latest: int | None, v: int | None) -> dict[str, Any]:
    """issue 2048：模板版本表一行——客户模板 / 公司模板 vN（导出过记的版本；未导出过 = 生成时用的生效版）/ 内置模板。"""
    if client:
        name, v = "客户模板", None
    elif v is not None or latest is not None:
        name = f"公司模板 v{v if v is not None else latest}"
    else:
        name = "内置模板"
    return {"code": d.code, "title": d.title, "template": name, "used": v}


def _targets(d: Deliverable, changed: list[dict[str, str]]) -> list[tuple[str | None, int | None]]:
    lines = [x["text"] for x in changed]
    return [(d.code, s.seq) for s in d.sections
            if (t := (s.title or "").strip()) and any(t in ln for ln in lines)]


def rebase(db: Session, user: User, p: Project, code: str = "") -> dict[str, Any]:
    """按新版重套：code 给了只套这一件（已外发 / 已签 409），空 = 全部可套的（跳过锁定项）。"""
    require_manager(db, user, p, "只有本项目的项目经理能按新版重套", err=RebaseError, action=REBASE_ACTION,
                    commit=True)
    state = updates(db, user, p)
    items = [x for x in state["items"] if not code or x["code"] == code]
    if code and not items:
        raise RebaseError(404, "这份交付件没有可重套的新版")
    if code and items[0]["locked"]:
        raise RebaseError(409, items[0]["hint"])
    by_code = {d.code: d for d in p.deliverables}
    done = []
    for it in items:
        if it["locked"]:
            continue
        d = by_code[it["code"]]
        changed = [ln for x in it["diff"] if x["part"] == CONTENT_PART for ln in x["diff"]]
        targets = _targets(d, changed)
        marked = on_upstream_change(db, p, f"公司模板升版 v{it['latest']}", targets) if targets else 0
        audit.record(db, actor=user.username, action=REBASE_ACTION, result="allowed", project_code=p.code,
                     deliverable=d.code, from_version=it["used"], to_version=it["latest"], sections=marked,
                     parts=len(it["diff"]))
        done.append({"code": d.code, "from": it["used"], "to": it["latest"], "marked": marked})
    db.commit()
    return {"rebased": done, **updates(db, user, p)}
