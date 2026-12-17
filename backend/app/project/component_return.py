"""四期 A43：下载改完传回（docs/交付链输入输出方案.md 第七节 10）——第一步：PPT 组件。

1. 导出时正文页每个元素带隐藏编号（export_pptx：形状名 cp:p页号:title / points / chart / notes，续页标题 title~n，
   其余形状 cp:x；页号与 A35③ 按组件改稿 component_edit 一致）；文档属性“标识”写导出编号，页脚导出编号兜底。
2. 传回时按导出编号在审计里找到本交付件的 PPT 导出记录，取导出时各章版本，按同样规则切页，逐页逐元素比对：
   - 要点、讲稿、标题、表格格子改了 → 用 A35 的意图识别（rework.classify）分为 措辞 / 口径 / 事实；
   - 位置、大小或加粗变了而文字没变 → 版式（只影响 PPT，不回写正文，不需要确认）；
   - 某页的编号全没了 → 结构：紧接上一页且要点并进了上一页算“并页”，否则“删页”；
   - 没有编号的文字（新加的文本框、复制出来的页）→ 新增，加在前一个带编号的页之后并提示核对。
3. 措辞、新增直接生效；事实要选 回写并同步其他组件（sync：引用同一证据的其他章标“需更新”）/ 只改这一处（here）/
   不要（skip）；口径要选 全项目（project：返回待转定制项的清单，由界面走 A30 定制项入口）/ 只改这一处 / 不要；
   结构要选 apply / skip，apply 只有项目经理能选（否则 403）。还有没选的，返回 needs_decision、一处不写；
   文件不保存，界面带着选择把同一个文件再传一次（无状态，不加表）。
4. 写入只经 deliverables.write_section（机密级检测、来源核对、版本只追加、顾问手改即人工定稿），修改说明记
   “PPT 传回（导出编号）”；导出后平台里改过同一章的报冲突（409，一章都不写）；严格保护拒收、已签署 409。
   写完自动发起质量评审（同 Word 回传）。审计 deliverable.component_return 只记导出编号、章号、各类改动计数。
Word 组件的逐章回传沿用 word_return.py（A32①）；Excel 发现表的导出与传回是下一步。
"""
from __future__ import annotations

import difflib
import hashlib
import io
import json
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from pptx import Presentation
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import PROJECT_MANAGER, membership
from ..models import AuditLog, Deliverable, Project, User
from ..services import guard
from . import deliverables as dsvc
from . import loops
from .component_edit import _split_pages
from .export import _BOLD, _BULLET, _HEADING, _NUMBERED, _REF, _TABLE_SEP, EXPORT_MARK
from .export_pptx import _NOTES, HIDDEN_PREFIX
from .rework import FACT, TONE, WORDING, classify
from ..core.errors import ServiceError

ACTION = "deliverable.component_return"
MAX_BYTES = 20 * 1024 * 1024
MAX_UNZIPPED = 10 * MAX_BYTES
NOTE = "PPT 传回（导出编号 {}）"
LAYOUT, STRUCT, NEW = "版式", "结构", "新增"
OPTIONS = {FACT: ("sync", "here", "skip"), TONE: ("project", "here", "skip"), STRUCT: ("apply", "skip")}
EXCERPT = 60
_EXPORT_ID = re.compile(r"^[0-9A-F]{8}$")
_FOOTER_ID = re.compile(r"导出编号\s*([0-9A-F]{8})")
_TAG = re.compile(r"^cp:p(\d+):(title|points|chart|notes)(?:~(\d+))?$")
_EV_CODE = re.compile(r"\[((?:I|D|O|S)-\d+)")


class ReturnError(ServiceError, ValueError):
    pass


@dataclass
class Item:
    id: str
    no: int
    seq: int
    element: str
    category: str
    old: str
    new: str
    kind: str = ""
    hint: str = ""
    ops: list[tuple[int, str, list[str]]] = field(default_factory=list)   # (行号, before/replace/after, 行)

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "no": self.no, "seq": self.seq, "element": self.element, "category": self.category,
                "kind": self.kind, "old": self.old[:EXCERPT], "new": self.new[:EXCERPT], "hint": self.hint,
                "options": list(OPTIONS.get(self.category, ()))}


@dataclass
class _Got:                                     # 传回文件里一页的内容
    title: str | None = None
    points: list[tuple[str, str]] = field(default_factory=list)          # (纯文字, Markdown)
    notes: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    has_chart: bool = False
    moved: bool = False
    bold_changed: bool = False


# ---------------- 读文件 ----------------

def _open(data: bytes):
    if len(data) > MAX_BYTES:
        raise ReturnError(413, f"文件超过 {MAX_BYTES // 1024 // 1024}MB")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if "ppt/presentation.xml" not in z.namelist():
                raise ReturnError(422, "只收 PowerPoint（.pptx）文件，请上传本平台导出、改好后另存的 .pptx")
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                raise ReturnError(422, "文件解压后过大")
        return Presentation(io.BytesIO(data))
    except ReturnError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ReturnError(422, "PPT 文件无法打开（可能已损坏或加密），请上传本平台导出的 .pptx") from e


def _export_ids(prs) -> list[str]:
    ids: list[str] = []
    ident = (prs.core_properties.identifier or "").strip()
    if ident.startswith(EXPORT_MARK):
        ids.append(ident[len(EXPORT_MARK):])
    for s in prs.slides:
        for sh in s.shapes:
            if sh.has_text_frame:
                ids += _FOOTER_ID.findall(sh.text_frame.text)
    return [x for x in dict.fromkeys(ids) if _EXPORT_ID.match(x)]


def _find_export(db: Session, project: Project, d: Deliverable, ids: list[str]) -> tuple[str, dict[int, int]] | None:
    for eid in ids:
        for a in db.scalars(select(AuditLog).where(AuditLog.action == "deliverable.export",
                                                   AuditLog.result == "allowed",
                                                   AuditLog.project_code == project.code,
                                                   AuditLog.detail.like(f'%"export_id": "{eid}"%'))):
            try:
                det = json.loads(a.detail)
            except ValueError:
                continue
            if det.get("export_id") == eid and det.get("deliverable") == d.code and det.get("format") == "pptx":
                return eid, {int(k): int(v) for k, v in (det.get("versions") or {}).items()}
    return None


def _para_md(p) -> tuple[str, str, bool]:
    """段落 → (纯文字, Markdown（加粗保留）, 有无加粗)。"""
    plain = "".join(r.text for r in p.runs).strip()
    md = "".join(f"**{r.text}**" if r.font.bold and r.text.strip() else r.text for r in p.runs).strip()
    return plain, md.replace("****", ""), any(r.font.bold for r in p.runs if r.text.strip())


def _read(prs, w: int, h: int) -> tuple[dict[int, _Got], list[tuple[int | None, list[str]]]]:
    """→ ({页号: 内容}, [(前一个带编号的页号, 新增文字行)])。复制出来的重复编号页按新增处理。"""
    got: dict[int, _Got] = {}
    seen: set[tuple[int, int]] = set()
    added: list[tuple[int | None, list[str]]] = []
    last: int | None = None
    box = (int(w * 0.06), int(h * 0.22), int(w * 0.88), int(h * 0.66))
    for s in prs.slides:
        tags = [(sh, _TAG.match(sh.name)) for sh in s.shapes]
        heads = [(int(m.group(1)), int(m.group(3) or 0)) for _, m in tags if m and m.group(2) == "title"]
        dup = bool(heads) and heads[0] in seen
        seen.update(heads)
        extra: list[str] = []
        for sh, m in tags:
            if m and not dup:
                no, kind = int(m.group(1)), m.group(2)
                g = got.setdefault(no, _Got())
                last = no
                if kind == "title" and not m.group(3):
                    g.title = sh.text_frame.text.strip()
                elif kind == "points":
                    for p in sh.text_frame.paragraphs:
                        plain, md, _ = _para_md(p)
                        if plain:
                            g.points.append((plain, md))
                    g.moved |= (sh.left, sh.top, sh.width, sh.height) != box
                elif kind == "chart" and sh.has_table:
                    rows = [[c.text_frame.text.strip() for c in r.cells] for r in sh.table.rows]
                    g.rows += rows if not g.has_chart else rows[1:]          # 续页表头重复，去掉
                    g.has_chart = True
                    g.moved |= (sh.left, sh.top) != box[:2]
            elif not sh.name.startswith(HIDDEN_PREFIX) or dup and m:
                if sh.has_text_frame:
                    extra += [t for p in sh.text_frame.paragraphs if (t := _para_md(p)[1])]
        if s.has_notes_slide:
            for sh in s.notes_slide.shapes:
                m = _TAG.match(sh.name)
                if m and m.group(2) == "notes" and not dup:
                    got.setdefault(int(m.group(1)), _Got()).notes = [
                        t for p in sh.text_frame.paragraphs if (t := "".join(r.text for r in p.runs).strip())]
        if extra:
            added.append((last, extra))
    return got, added


# ---------------- 导出时的页 ----------------

def _render(line: str) -> str:
    s = line.strip()
    if m := _BULLET.match(line):
        text = "• " + m.group(1)
    elif _NUMBERED.match(line) and not _REF.match(s):
        text = s
    else:
        text = s.lstrip("> ").strip()
    return _BOLD.sub(r"\1", text)


def _to_line(orig: str | None, md: str) -> str:
    md = md.strip()
    if md.startswith("• ") or md.startswith("**• "):
        md = md.replace("• ", "", 1)
        bullet = True
    else:
        bullet = False
    if orig is not None and (m := _BULLET.match(orig)):
        return orig[:m.start(1)] + md
    if orig is not None and orig.strip().startswith(">"):
        return "> " + md
    return f"- {md}" if bullet else md


def _plain(text: str) -> str:
    return _BOLD.sub(r"\1", text).replace("• ", "", 1).strip()


def _table_lines(src: list[str], page: dict[str, Any]) -> list[int]:
    return [i for i in range(page["start"], page["end"])
            if src[i].strip().startswith("|") and not _TABLE_SEP.match(src[i].strip())]


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


# ---------------- 比对 ----------------

class _Diff:
    def __init__(self) -> None:
        self.items: list[Item] = []

    def add(self, no: int, seq: int, element: str, old: str, new: str, ops: list, category: str = "",
            kind: str = "", hint: str = "") -> None:
        cat = category or classify(_plain(old), _plain(new))["intent"]
        self.items.append(Item(f"c{len(self.items) + 1}", no, seq, element, cat, old, new, kind, hint, ops))


def _diff_points(df: _Diff, no: int, seq: int, page: dict, src: list[str], new: list[tuple[str, str]]) -> None:
    lines = [i for i in page["lines"] if not _NOTES.match(src[i].strip())]
    old = [_render(src[i]) for i in lines]
    sm = difflib.SequenceMatcher(None, old, [p for p, _ in new], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        if op == "replace" and i2 - i1 == j2 - j1:
            for k in range(i2 - i1):
                i = lines[i1 + k]
                df.add(no, seq, "point", old[i1 + k], new[j1 + k][0], [(i, "replace", [_to_line(src[i], new[j1 + k][1])])])
            continue
        add = [_to_line(src[lines[i1]] if i1 < i2 else None, md) for _, md in new[j1:j2]]
        ops: list[tuple[int, str, list[str]]] = [(lines[k], "replace", []) for k in range(i1, i2)]
        if add:
            if i1 < i2:
                ops[0] = (lines[i1], "replace", add)
            elif i1 > 0:
                ops.append((lines[i1 - 1], "after", add))
            elif lines:
                ops.append((lines[0], "before", add))
            elif page["heading"] is not None:
                ops.append((page["heading"], "after", ["", *add]))
            else:
                ops.append((page["start"], "before", [*add, ""]))
        df.add(no, seq, "point", "\n".join(old[i1:i2]), "\n".join(p for p, _ in new[j1:j2]), ops)


def _diff_page(df: _Diff, no: int, seq: int, page: dict, src: list[str], g: _Got,
               trim: int = 0) -> None:
    if g.title is not None and g.title != _BOLD.sub(r"\1", page["title"]):
        old_t = page["title"]
        if page["heading"] is not None and " · " in g.title:
            m = _HEADING.match(src[page["heading"]].strip())
            df.add(no, seq, "title", old_t, g.title,
                   [(page["heading"], "replace", [f"{m.group(1) if m else '###'} {g.title.split(' · ', 1)[1]}"])])
        else:
            df.add(no, seq, "title", old_t, g.title, [], category=WORDING, hint="章名请在大纲里改，本处未改")
    points = g.points[:len(g.points) - trim] if trim else g.points
    _diff_points(df, no, seq, page, src, points)
    nl = [i for i in page["lines"] if (m := _NOTES.match(src[i].strip()))]
    old_n = [_NOTES.match(src[i].strip()).group(1).replace("**", "") for i in nl]
    if nl and g.notes != old_n:
        if len(g.notes) == len(nl):
            for i, o, n in zip(nl, old_n, g.notes, strict=True):
                if o != n:
                    m = _NOTES.match(src[i].strip())
                    df.add(no, seq, "notes", o, n, [(i, "replace", [src[i].strip()[:m.start(1)] + n])])
        else:
            df.add(no, seq, "notes", "\n".join(old_n), "\n".join(g.notes), [], category=WORDING,
                   hint="讲稿段数变了，本处未改；请在平台里改讲稿")
    if page.get("table") and g.has_chart:
        tl = _table_lines(src, page)
        old_rows = [_cells(src[i]) for i in tl]
        if len(old_rows) == len(g.rows) and all(len(a) == len(b) for a, b in zip(old_rows, g.rows, strict=True)):
            for i, a, b in zip(tl, old_rows, g.rows, strict=True):
                if a != b:
                    row = "| " + " | ".join(x.replace("|", "／") for x in b) + " |"
                    df.add(no, seq, "chart", " | ".join(a), " | ".join(b), [(i, "replace", [row])])
        elif old_rows != g.rows:
            df.add(no, seq, "chart", f"{len(old_rows)} 行", f"{len(g.rows)} 行", [], category=WORDING,
                   hint="表格行列数变了，本处未改；增删发现请到 Excel 发现表改")
    if g.moved:
        df.add(no, seq, "layout", "", "", [], category=LAYOUT, hint="版式只影响 PPT，不回写正文和其他组件")


def _compare(pages: list[tuple[dict, list[str]]], got: dict[int, _Got],
             added: list[tuple[int | None, list[str]]]) -> _Diff:
    df = _Diff()
    merged: dict[int, int] = {}                                      # 被并的页号 → 并进去的要点条数
    for no in range(2, len(pages) + 1):
        page, src = pages[no - 1]
        prev, _ = pages[no - 2]
        if no in got or no - 1 not in got or prev["seq"] != page["seq"] or page["heading"] is None or page.get("table"):
            continue
        mine = [_render(src[i]) for i in page["lines"] if not _NOTES.match(src[i].strip())]
        tail = [p for p, _ in got[no - 1].points][-len(mine):] if mine else []
        if mine and tail == mine:
            merged[no] = len(mine)
    for no, (page, src) in enumerate(pages, start=1):
        seq = page["seq"]
        if no in got:
            _diff_page(df, no, seq, page, src, got[no], trim=merged.get(no + 1, 0))
        elif no in merged:
            df.add(no, seq, "page", page["title"], pages[no - 2][0]["title"],
                   [(page["heading"], "replace", [])], category=STRUCT, kind="并页",
                   hint=f"第 {no} 页并进了第 {no - 1} 页")
        elif page["end"] > page["start"]:
            df.add(no, seq, "page", page["title"], "", [(i, "replace", []) for i in range(page["start"], page["end"])],
                   category=STRUCT, kind="删页")
    for after, lines in added:
        no = after or 1
        page, src = pages[no - 1]
        anchor = max(page["end"] - 1, page["start"])
        new = [ln if ln.startswith(("- ", "|", "#")) else ln.replace("• ", "- ", 1) for ln in lines]
        df.add(no, page["seq"], "new", "", "\n".join(lines), [(anchor, "after", ["", *new, ""])],
               category=NEW, hint=f"编号丢失，按新增内容加在第 {no} 页之后，请核对位置")
    return df


def _apply_ops(src: list[str], ops: list[tuple[int, str, list[str]]]) -> str:
    before: dict[int, list[str]] = {}
    after: dict[int, list[str]] = {}
    repl: dict[int, list[str]] = {}
    for i, how, lines in ops:
        if how == "replace":
            repl[i] = lines
        else:
            (before if how == "before" else after).setdefault(i, []).extend(lines)
    out: list[str] = []
    for i, line in enumerate(src or [""]):
        out += before.get(i, [])
        out += repl.get(i, [line])
        out += after.get(i, [])
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


# ---------------- 传回 ----------------

def _refuse(db: Session, user: User, project: Project, d: Deliverable, reason: str, status: int, detail: object,
            **meta) -> None:
    audit.record(db, actor=user.username, action=ACTION, result="blocked", project_code=project.code,
                 deliverable=d.code, component="pptx", reason=reason, **meta)
    db.commit()
    raise ReturnError(status, detail)


def apply(db: Session, user: User, project: Project, d: Deliverable, data: bytes,
          decisions: dict[str, str], dry_run: bool = False) -> dict[str, Any]:
    """dry_run：六期 A210 统一导入先出变更集——比对、机密级检测照常，一处不写、不记审计结果。"""
    meta = {"size": len(data), "file_sha": hashlib.sha256(data).hexdigest()[:16]}
    if project.tier == "strict":
        _refuse(db, user, project, d, "strict", 422,
                "严格保护项目不收传回的文件：导出稿带回现场回填后不再进入平台，修改请在平台里按占位符写", **meta)
    if d.status == "signed":
        _refuse(db, user, project, d, "signed", 409, f"{d.code} 已签署，不能再修改", **meta)
    prs = _open(data)
    found = _find_export(db, project, d, _export_ids(prs))
    if found is None:
        _refuse(db, user, project, d, "unknown_export", 422,
                f"不是本平台导出的 {d.code} PPT（找不到导出编号），请先在本页下载 PPT 再改", **meta)
    eid, versions = found
    pages: list[tuple[dict, list[str]]] = []
    srcs: dict[int, list[str]] = {}
    for sec in d.sections:
        v = dsvc.get_version(sec, versions.get(sec.seq, 0)) if versions.get(sec.seq) else None
        body = v.body if v else ""
        srcs[sec.seq] = body.splitlines()
        pages += [(p, srcs[sec.seq]) for p in _split_pages(sec.seq, f"{sec.seq}　{sec.title}", body)]
    got, added = _read(prs, int(prs.slide_width), int(prs.slide_height))
    items = _compare(pages, got, added).items
    out: dict[str, Any] = {"export_id": eid, "items": [i.public() for i in items], "needs_decision": False,
                           "changed": [], "project_wide": [], "marked": 0, "review": None, "review_note": ""}
    if not items:
        _refuse(db, user, project, d, "no_change", 422, "没有找到改动（与导出时一致）", export_id=eid, **meta)
    if (g := guard.check("\n".join(i.new for i in items))).blocked:
        _refuse(db, user, project, d, "guard", 422,
                {"blocked": True, "summary": f"{g.summary()}，没有保存",
                 "findings": [{"kind": f.kind, "label": f.label, "excerpt": f.excerpt} for f in g.findings[:10]]},
                export_id=eid, categories=sorted({f.kind for f in g.findings}), **meta)
    pending = [i for i in items if i.category in OPTIONS and decisions.get(i.id) not in OPTIONS[i.category]]
    if dry_run:
        out["needs_decision"] = bool(pending)
        return out
    if pending:
        out["needs_decision"] = True
        return out
    m = membership(db, project.id, user.id)
    if any(i.category == STRUCT and decisions[i.id] == "apply" for i in items) and \
            (m is None or m.project_role != PROJECT_MANAGER):
        _refuse(db, user, project, d, "not_manager", 403, "删页、并页须项目经理确认：请项目经理传回同一文件，或选“不要”",
                export_id=eid, **meta)
    take = [i for i in items if i.ops and decisions.get(i.id, "") not in ("skip",)]
    by_seq: dict[int, list] = {}
    for i in take:
        by_seq.setdefault(i.seq, []).extend(i.ops)
    sections = {s.seq: s for s in d.sections}
    clash = [seq for seq in by_seq if sections[seq].current_version != versions.get(seq, 0)]
    if clash:
        _refuse(db, user, project, d, "conflict", 409,
                f"导出后平台里已改过第 {'、'.join(map(str, clash))} 章，请重新下载 PPT 再改", export_id=eid, **meta)
    plan = [(seq, _apply_ops(srcs[seq], ops)) for seq, ops in sorted(by_seq.items())]
    text = "\n".join(b for _, b in plan)
    if (g := guard.check(text)).blocked:
        _refuse(db, user, project, d, "guard", 422,
                {"blocked": True, "summary": f"{g.summary()}，没有保存",
                 "findings": [{"kind": f.kind, "label": f.label, "excerpt": f.excerpt} for f in g.findings[:10]]},
                export_id=eid, categories=sorted({f.kind for f in g.findings}), **meta)
    note = NOTE.format(eid)
    for seq, body in plan:
        if body == "\n".join(srcs[seq]).strip():
            continue
        try:
            w = dsvc.write_section(db, user, project, d, seq, body, note=note, base_version=versions.get(seq) or None)
        except dsvc.DeliverableError as e:
            raise ReturnError(e.status, e.detail) from e
        out["changed"].append({"seq": seq, "title": sections[seq].title, "from_version": versions.get(seq, 0),
                               "version": w.version.version})
    codes = set()
    for i in take:
        if i.category == FACT and decisions.get(i.id) == "sync":
            codes |= set(_EV_CODE.findall(i.old)) | set(_EV_CODE.findall(i.new))
        if i.category == TONE and decisions.get(i.id) == "project":
            out["project_wide"].append({"id": i.id, "old": i.old[:EXCERPT], "new": i.new[:EXCERPT]})
    if codes:
        targets: list[tuple[str | None, int | None]] = []
        for other in project.deliverables:
            for x in other.sections:
                ov = dsvc.get_version(x)
                if (other.id, x.seq) not in {(d.id, s) for s in by_seq} and ov and codes & set(_EV_CODE.findall(ov.body)):
                    targets.append((other.code, x.seq))
        if targets:
            out["marked"] = loops.on_upstream_change(db, project, f"事实更正（PPT 传回）：{d.code}", targets)
    counts = Counter(i.category for i in items if decisions.get(i.id) != "skip")
    audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=project.code,
                 deliverable=d.code, component="pptx", export_id=eid, changed=[x["seq"] for x in out["changed"]],
                 counts=dict(counts), skipped=sum(1 for i in items if decisions.get(i.id) == "skip"),
                 marked=out["marked"], **meta)
    db.commit()
    if out["changed"]:
        from . import quality                              # 避免循环导入：quality 依赖 deliverables

        db.refresh(d)
        try:
            r = quality.request_review(db, user, project, d, trigger="component-return")
            out["review"] = {"id": r.id, "status": r.status}
        except quality.QualityError as e:
            out["review_note"] = f"没有自动发起质量评审：{e.detail}；请稍后在本页发起"
    return out

