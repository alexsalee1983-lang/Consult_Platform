"""四期 A35③：按组件改稿——PPT 先选页再选元素、Excel 按行选发现（docs/交付链输入输出方案.md 第七节 9）。
不建表、不加迁移：三个组件同源（交付件各章正文 + 发现表），这里只是换个视角改同一份数据。
- PPT 页：按导出规则（export_pptx._Deck.section）把各章正文切页——小标题另起一页、表格单独一页；每页给标题、要点、
  图表（表格）、脚注（来源标注）、讲稿几类元素，并标“需更新”（上游变更未复核）/“人工定稿”（当前版本是顾问手改）。
  页上动作：改标题 / 改要点、删除、与相邻页调顺序（同一章内）、拆页、与下一页合并；都改写本章正文，经
  deliverables.write_section 写新版本（机密级检测、签署门禁、严格保护照旧），顾问手写即算人工定稿。图表数据不在页上改，
  回到发现表或事实（证据）改。整页重写用写稿助手（选中整页文字 + 一句话要求，A35②“几种改法”）。
- Excel 行：一行一条发现（findings 表）。可改优先级（须写理由）、编辑、合并到另一条、驳回；改动同步到 Word / PPT 里
  同一条发现所在的差距表行（按控制项编号或要求要点对上），写新版本。已签署的发现不能改（findings.EDITABLE）。
审计只记编号、动作、计数和理由长度，不记正文。
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..models import Deliverable, Finding, Project, User
from ..services import guard
from . import deliverables, findings, loops
from .export import _BULLET, _HEADING, _NUMBERED, _REF, _TABLE_SEP
from .export_pptx import _NOTES as _NOTES_RE
from .rework import human_final

NOTE = "按组件改稿"
PAGE_ACTIONS = ("edit", "delete", "move", "split", "merge")
ROW_ACTIONS = ("priority", "edit", "merge", "reject")
FINDING_DOWNSTREAM = ("D5", "D6", "D7")      # 发现表 → D5、D6、D7（D8 经 D4/D5/D7 签署影响卡跟进）
MIN_REASON = 4
ROW_FIELDS = {"item": "要求", "current": "现状", "recommendation": "整改", "priority": "优先级"}


class ComponentError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


# ---------------- PPT 页 ----------------

def _split_pages(seq: int, title: str, body: str) -> list[dict[str, Any]]:
    """一章正文 → 页（行号区间 [start, end)，与导出 PPT 的切页规则一致，超长续页不另计）。"""
    src = body.splitlines()
    pages: list[dict[str, Any]] = []
    started = False

    def new(start: int, heading: int | None, t: str) -> dict[str, Any]:
        return {"seq": seq, "title": t, "heading": heading, "start": start, "end": start, "lines": []}

    cur = new(0, None, title)
    i = 0
    while i < len(src):
        s = src[i].strip()
        if s.startswith("|"):
            j = i
            while j < len(src) and src[j].strip().startswith("|"):
                j += 1
            rows = [r for r in src[i:j] if not _TABLE_SEP.match(r.strip())]
            if cur["lines"]:
                cur["end"] = i
                pages.append(cur)
                start, heading = i, None
            else:                                   # 小标题紧跟表格：小标题归表格页
                start, heading = cur["start"], cur["heading"]
            pages.append({**new(start, heading, cur["title"]), "end": j, "table": len(rows)})
            started = True
            cur = new(j, None, cur["title"])
            i = j
            continue
        if m := _HEADING.match(s):
            if cur["lines"] or not started:
                cur["end"] = i
                pages.append(cur)
            started = True
            cur = new(i, i, f"{title} · {m.group(2).strip()}")
        elif s and not s.startswith("```") and not re.fullmatch(r"[-*_]{3,}", s):
            cur["lines"].append(i)
        i += 1
    if cur["lines"] or not started:
        cur["end"] = len(src)
        pages.append(cur)
    return pages


def _elements(page: dict[str, Any], src: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"kind": "title", "index": 0, "text": page["title"]}]
    if page.get("table"):
        out.append({"kind": "chart", "index": 0, "text": f"表格 {page['table'] - 1} 行",
                    "hint": "图表只换样式；数据回发现表或事实（证据）改"})
    refs: list[str] = []
    for n, i in enumerate(page["lines"]):
        line = src[i]
        s = line.strip()
        if m := _NOTES_RE.match(s):
            out.append({"kind": "notes", "index": n, "text": m.group(1).replace("**", "")})
            continue
        m = _BULLET.match(line)
        text = m.group(1) if m else s if (_NUMBERED.match(line) and not _REF.match(s)) else s.lstrip("> ").strip()
        out.append({"kind": "point", "index": n, "text": text})
        for r in _REF.finditer(s):
            ref = r.group(3) or (r.group(1) + (r.group(2) or ""))
            if ref not in refs:
                refs.append(ref)
    for r in (src[page["start"]:page["end"]] if page.get("table") else []):
        for m in _REF.finditer(r):
            ref = m.group(3) or (m.group(1) + (m.group(2) or ""))
            if ref not in refs:
                refs.append(ref)
    if refs:
        out.append({"kind": "footnote", "index": 0, "text": "来源：" + "；".join(refs)})
    return out


def _all_pages(d: Deliverable) -> list[tuple[dict[str, Any], list[str]]]:
    out = []
    for sec in d.sections:
        v = deliverables.get_version(sec)
        body = v.body if v else ""
        src = body.splitlines()
        for p in _split_pages(sec.seq, f"{sec.seq}　{sec.title}", body):
            out.append((p, src))
    return out


def pages(d: Deliverable) -> dict[str, Any]:
    by_seq = {s.seq: s for s in d.sections}
    items = []
    for no, (p, src) in enumerate(_all_pages(d), start=1):
        s = by_seq[p["seq"]]
        status = "需更新" if s.stale_reason else "人工定稿" if human_final(s) else ""
        items.append({"no": no, "seq": p["seq"], "title": p["title"], "status": status,
                      "elements": _elements(p, src)})
    return {"code": d.code, "pages": items, "actions": list(PAGE_ACTIONS)}


def _write(db: Session, user: User, project: Project, d: Deliverable, seq: int, src: list[str], what: str) -> int:
    body = "\n".join(src).strip()
    if not body:
        raise ComponentError(409, "本章只剩这一页，不能删；要删整章请到输出页调整组件清单")
    if guard.check(body).blocked:
        raise ComponentError(422, "内容命中机密级检测，没有保存")
    sec = deliverables.require_section(d, seq)
    res = deliverables.write_section(db, user, project, d, seq, body, note=f"{NOTE}：{what}",
                                     base_version=sec.current_version)
    return res.version.version


def page_action(db: Session, user: User, project: Project, d: Deliverable, no: int, action: str,
                payload: dict[str, Any]) -> dict[str, Any]:
    if action not in PAGE_ACTIONS:
        raise ComponentError(422, "动作取值不对")
    allp = _all_pages(d)
    if not 1 <= no <= len(allp):
        raise ComponentError(404, "没有这一页")
    page, src = allp[no - 1]
    src = list(src)
    seq = page["seq"]
    same = [p for p, _ in allp if p["seq"] == seq]
    k = same.index(page)
    if action == "edit":
        text = str(payload.get("text") or "").strip()
        if not text or "\n" in text or len(text) > 500:
            raise ComponentError(422, "改后的文字应为一行、不超过 500 字")
        if payload.get("element") == "title":
            if page["heading"] is None:
                raise ComponentError(409, "本页标题是章标题，请在大纲里改章名")
            m = _HEADING.match(src[page["heading"]].strip())
            src[page["heading"]] = f"{m.group(1) if m else '###'} {text}"
        elif payload.get("element") == "point":
            idx = payload.get("index")
            if not isinstance(idx, int) or not 0 <= idx < len(page["lines"]):
                raise ComponentError(422, "没有这条要点")
            i = page["lines"][idx]
            m = _BULLET.match(src[i])
            src[i] = src[i][:m.start(1)] + text if m else text
        else:
            raise ComponentError(422, "只能改标题或要点；图表数据回发现表或事实改")
    elif action == "delete":
        if page["end"] <= page["start"]:
            raise ComponentError(409, "这是章标题页，没有内容可删")
        del src[page["start"]:page["end"]]
    elif action == "move":
        step = payload.get("dir")
        if step not in (-1, 1) or not 0 <= k + step < len(same):
            raise ComponentError(409, "只能在同一章内和相邻页调顺序")
        a, b = (same[k], same[k + 1]) if step == 1 else (same[k - 1], same[k])
        if any(x["heading"] is None and not x.get("table") for x in (a, b)):
            raise ComponentError(409, "章首页和没有小标题的页不能调顺序")
        src = src[:a["start"]] + src[b["start"]:b["end"]] + src[a["end"]:b["start"]] + src[a["start"]:a["end"]] + src[b["end"]:]
    elif action == "split":
        pts = page["lines"]
        if len(pts) < 2 or page.get("table"):
            raise ComponentError(409, "至少两条要点的文字页才能拆页")
        at = pts[len(pts) // 2]
        name = page["title"].split(" · ", 1)[1] if " · " in page["title"] else page["title"].split("　", 1)[-1]
        src.insert(at, f"### {name}（续）")
    elif action == "merge":
        if k + 1 >= len(same):
            raise ComponentError(409, "本页是本章最后一页，没有可合并的下一页")
        nxt = same[k + 1]
        if page.get("table") or nxt.get("table") or nxt["heading"] is None:
            raise ComponentError(409, "只能合并相邻的文字页")
        del src[nxt["heading"]]
    version = _write(db, user, project, d, seq, src, f"PPT 第 {no} 页 {action}")
    audit.record(db, actor=user.username, action="deliverable.component_edit", result="allowed",
                 project_code=project.code, deliverable=d.code, component="pptx", page=no, seq=seq, op=action)
    return {"no": no, "seq": seq, "version": version, "status": "人工定稿",
            "hint": "只改了 PPT 这一页对应的正文；Word 报告同章同步为同一版本"}


# ---------------- Excel 行 ----------------

def _row_match(cells: list[str], f: Finding) -> bool:
    return bool(f.control_code and f.control_code in cells) or bool(f.item and f.item in cells)


def _sync_tables(src: list[str], f: Finding, changes: dict[str, str] | None) -> tuple[list[str], int]:
    """差距表里这条发现的行：changes=None 删行，否则按表头改对应格子。返回新正文行和改动行数。"""
    out, n, header = [], 0, None
    for line in src:
        s = line.strip()
        if not s.startswith("|"):
            header = None
            out.append(line)
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if header is None:
            header = cells
            out.append(line)
            continue
        if _TABLE_SEP.match(s) or not _row_match(cells, f):
            out.append(line)
            continue
        n += 1
        if changes is None:
            continue
        for name, value in changes.items():
            col = next((j for j, h in enumerate(header) if ROW_FIELDS[name] in h), None)
            if col is not None and col < len(cells):
                cells[col] = value.replace("|", "／")
        out.append("| " + " | ".join(cells) + " |")
    return out, n


def _places(d_list: list[Deliverable], f: Finding) -> list[dict[str, Any]]:
    out = []
    for d in d_list:
        page_no = {}
        for no, (p, src) in enumerate(_all_pages(d), start=1):
            if p.get("table") and any(_row_match([c.strip() for c in r.strip().strip("|").split("|")], f)
                                      for r in src[p["start"]:p["end"]]):
                page_no.setdefault(p["seq"], []).append(no)
        for seq, nos in page_no.items():
            out.append({"deliverable": d.code, "seq": seq, "pages": nos})
    return out


def rows(db: Session, project: Project) -> dict[str, Any]:
    ds = list(project.deliverables)
    items = []
    for f in findings.list_for_project(db, project):
        items.append({"fid": f.fid, "control_code": f.control_code, "domain": f.domain, "item": f.item,
                      "current": f.current, "recommendation": f.recommendation, "priority": f.priority,
                      "conclusion": f.conclusion, "status": f.status,
                      "editable": f.status in findings.EDITABLE, "places": _places(ds, f)})
    return {"rows": items, "actions": list(ROW_ACTIONS), "priorities": [p for p in findings.PRIORITIES if p]}


def _finding(db: Session, project: Project, fid: str) -> Finding:
    f = db.scalar(select(Finding).where(Finding.project_id == project.id, Finding.fid == fid))
    if f is None:
        raise ComponentError(404, "没有这条发现")
    if f.status not in findings.EDITABLE:
        raise ComponentError(409, "发现已签署，不能再改；整改进展用状态推进")
    return f


def _sync(db: Session, user: User, project: Project, f: Finding, changes: dict[str, str] | None,
          what: str) -> list[dict[str, Any]]:
    synced = []
    for d in project.deliverables:
        if d.status == "signed":
            continue
        for sec in d.sections:
            v = deliverables.get_version(sec)
            if not v:
                continue
            src, n = _sync_tables(v.body.splitlines(), f, changes)
            if n:
                version = _write(db, user, project, d, sec.seq, src, f"发现表 {f.fid} {what}")
                synced.append({"deliverable": d.code, "seq": sec.seq, "version": version})
    return synced


def row_action(db: Session, user: User, project: Project, fid: str, action: str,
               payload: dict[str, Any]) -> dict[str, Any]:
    if action not in ROW_ACTIONS:
        raise ComponentError(422, "动作取值不对")
    f = _finding(db, project, fid)
    # 同步用改前的编号 / 要点对行
    probe = Finding(control_code=f.control_code, item=f.item)
    reason = ""
    try:
        if action == "priority":
            pr = payload.get("priority")
            reason = str(payload.get("reason") or "").strip()
            if pr not in findings.PRIORITIES or not pr:
                raise ComponentError(422, "优先级应为 高 / 中 / 低")
            if len(reason) < MIN_REASON or len(reason) > 200:
                raise ComponentError(422, f"改优先级须写理由（{MIN_REASON}～200 字）")
            if guard.check(reason).blocked:
                raise ComponentError(422, "理由命中机密级检测，没有保存")
            findings.update(db, f, {"priority": pr})
            changes = {"priority": pr}
        elif action == "edit":
            fields = {k: v for k, v in (payload.get("fields") or {}).items() if k in ("item", "current", "recommendation")}
            if not fields:
                raise ComponentError(422, "只能改 要求 / 现状 / 整改建议")
            findings.update(db, f, fields)
            changes = {k: str(v).strip() for k, v in fields.items()}
        elif action == "merge":
            into = _finding(db, project, str(payload.get("into") or ""))
            if into.id == f.id:
                raise ComponentError(422, "不能合并到自己")
            merged = "；".join(x for x in (into.current, f.current) if x)[:findings.TEXT_FIELDS["current"]]
            refs = list(dict.fromkeys([*(into.evidence_refs or []), *(f.evidence_refs or [])]))
            findings.update(db, into, {"current": merged, "evidence_refs": refs})
            db.delete(f)
            changes = None
        else:                                                              # reject：驳回 = 这条不算发现
            db.delete(f)
            changes = None
    except findings.FindingError as e:
        raise ComponentError(e.status, e.detail) from e
    db.flush()
    synced = _sync(db, user, project, probe, changes, action)
    if action in ("priority", "reject"):           # 五期 A81：发现表改优先级 / 驳回，依据发现表的 D5～D7 标“需更新”
        loops.on_upstream_change(db, project, f"发现表 {fid} {'改优先级' if action == 'priority' else '驳回'}",
                                 [(dc, None) for dc in FINDING_DOWNSTREAM])
    if action == "merge":
        target = db.scalar(select(Finding).where(Finding.project_id == project.id, Finding.fid == payload["into"]))
        if target is not None:
            synced += _sync(db, user, project, target, {"current": target.current}, "merge")
    db.commit()
    audit.record(db, actor=user.username, action="deliverable.component_edit", result="allowed",
                 project_code=project.code, component="xlsx", fid=fid, op=action, synced=len(synced),
                 reason_len=len(reason), reason_sha=hashlib.sha256(reason.encode()).hexdigest()[:12] if reason else "")
    return {"fid": fid, "op": action, "synced": synced}
