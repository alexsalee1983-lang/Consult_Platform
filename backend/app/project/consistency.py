"""跨交付件一致性核对与项目术语表、关键数字表（五期 A62，docs/交付链人机分工与页面.md 第七节 2）。

1. 建表（build）：从 D1、D3 当前正文按程序规则自动建，整表重算、可重复执行，不调模型、不给人工编辑入口。
   - 术语：以“部 / 中心 / 处 / 科 / 室 / 团队 / 小组”结尾的是部门，以“系统 / 平台”结尾的是系统，
     “（简称 X）”记简称及其全称。
   - 关键数字：一句里“说法 + 数字 + 单位”，按单位分人数、金额、时限、数量；同一说法 D3 优先（事实清单晚于启动包）。
2. 起草取用（prompt_block）：交付链每一步把术语表与关键数字表交给 Agent，要求统一称呼和数字。
3. 签署前比对（raise_cards，提交签署前和自动提交前调用）：D4～D8 正文里同一说法的数字与表里不同、
   部门或系统的称呼与表里相近但不同，出“一致性核对”平台卡（每份最多 MAX_CARDS 张）；卡没处理完不能提交签署（gate_reason）。
   卡选 A“按表改”：该章标“需更新”，改写后才放行；选 B“这里也对”：保留，同一处不再出卡。
审计只记份数、条数和卡数，不记正文。
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Confirmation, Deliverable, Project, ProjectTerm, User
from . import deliverables, voice

KIND = "一致性核对"
SOURCES = ("D1", "D3")
CHECKED = ("D4", "D5", "D6", "D7", "D8")
MAX_CARDS = 5
MAX_ROWS = 80                    # 交给 Agent 的条数上限
STALE = "一致性核对：按术语表与关键数字表改正"
SIMILAR = 0.75
TABLE_KINDS = ("term", "number")   # 本模块管的两类；opinion、avoid 是项目口径，归 voice.py（A223）

_DEPT = ("部", "中心", "处", "科", "室", "团队", "小组")
_SYS = ("系统", "平台")
_NAME = re.compile(r"[A-Za-z0-9一-龥]{1,10}(?:中心|团队|小组|系统|平台|部(?!门|长|署|分|件|位)|处(?!理|置|罚|长)"
                   r"|科(?!技|学|目|长)|室(?!内|外))")
_SPLIT = re.compile(r"[\s，。；、：:（）()“”\"《》\[\]【】,.;!?！？]|的|和|与|及|在|由|对|为|是|有|将|向|从|按|把|被|等|"
                    r"负责|现有|全部|设立|设置|建立|统一|新建|组建|包括|其中|目前|已经|已|各")
_ALIAS = re.compile(r"([A-Za-z0-9一-龥]{2,20})[（(]\s*(?:以下)?简称[“\"]?([A-Za-z0-9一-龥]{1,12})[”\"]?\s*[）)]")
_UNIT = {"人": "人数", "名": "人数", "万元": "金额", "亿元": "金额", "元": "金额", "小时": "时限", "分钟": "时限",
         "个工作日": "时限", "工作日": "时限", "天": "时限", "个月": "时限", "台": "数量", "套": "数量", "条": "数量",
         "个": "数量"}
_NUM = re.compile(r"(\d+(?:\.\d+)?)\s*(" + "|".join(sorted(_UNIT, key=len, reverse=True)) + r")(?![A-Za-z一-龥]{0,0}[A-Za-z])")
_TAIL = re.compile(r"(?:必须|应当|应在|应|须|需|现有|共有|共计|合计|总计|约为|约|共|为|有|达到|达|计|是|配置|配备|仅|只有|在岗|：|:|\s)+$")
_HEAD = re.compile(r"^(?:其中|目前|现|全部|已|各|另|该|本)+")
_REF = re.compile(r"\[[A-Z]-\d+\]|\[推断\]|【依据：[^】]*】")


@dataclass
class Row:
    kind: str
    category: str
    name: str
    value: str
    source: str
    seq: int | None


def _clean(text: str) -> str:
    return _REF.sub("", text or "")


def terms_in(text: str) -> list[tuple[str, str]]:
    """正文里的部门、系统名称：[(名称, 类别)]，按出现顺序去重。"""
    out: dict[str, str] = {}
    for seg in _SPLIT.split(_clean(text)):
        seg = seg.strip()
        if len(seg) < 2:
            continue
        for m in _NAME.finditer(seg):
            name = m.group(0)
            if len(name) < 3 or name.isdigit():
                continue
            out.setdefault(name, "系统" if name.endswith(_SYS) else "部门")
    return list(out.items())


def numbers_in(text: str) -> list[tuple[str, str, str]]:
    """正文里的关键数字：[(说法, 类别, 值)]。说法取同一分句里数字前面的部分，去掉“现有、共、为”等。"""
    out = []
    for clause in re.split(r"[，。；;,\n]", _clean(text)):
        for m in _NUM.finditer(clause):
            head = _TAIL.sub("", clause[:m.start()]).strip()
            parts = [x for x in _SPLIT.split(head) if x and x.strip()]
            label = _HEAD.sub("", _TAIL.sub("", parts[-1].strip()) if parts else "")[-12:]
            if len(label) < 2 or re.search(r"\d", label):
                continue
            num = m.group(1).rstrip("0").rstrip(".") if "." in m.group(1) else m.group(1)
            out.append((label, _UNIT[m.group(2)], f"{num}{m.group(2)}"))
    return out


def _texts(db: Session, project: Project, code: str) -> list[tuple[int, str]]:
    d = deliverables.get_deliverable(db, project, code)
    if d is None:
        return []
    return [(s.seq, f"{s.title}\n{v.body}") for s in d.sections if (v := deliverables.get_version(s)) is not None]


def extract(db: Session, project: Project) -> list[Row]:
    """按 D3 → D1 的顺序收集（同一说法 D3 优先）。"""
    rows: dict[tuple[str, str], Row] = {}
    for code in ("D3", "D1"):
        for seq, text in _texts(db, project, code):
            for full, short in _ALIAS.findall(_clean(text)):
                rows.setdefault(("term", short), Row("term", "简称", short, full[-20:], code, seq))
            for name, cat in terms_in(text):
                rows.setdefault(("term", name), Row("term", cat, name, "", code, seq))
            for label, cat, value in numbers_in(text):
                rows.setdefault(("number", label), Row("number", cat, label, value, code, seq))
    return list(rows.values())


def build(db: Session, project: Project) -> list[ProjectTerm]:
    """整表重算（只在 D1、D3 有正文时有内容）。只 flush，调用方提交。"""
    rows = extract(db, project)
    db.execute(delete(ProjectTerm).where(ProjectTerm.project_id == project.id,   # 项目口径（A223）不在重算范围
                                         ProjectTerm.kind.in_(TABLE_KINDS)))
    now = utcnow()
    for r in rows:
        db.add(ProjectTerm(project_id=project.id, kind=r.kind, category=r.category, name=r.name[:64],
                           value=r.value[:64], source=r.source, section_seq=r.seq, created_at=now))
    db.flush()
    return table(db, project)


def table(db: Session, project: Project) -> list[ProjectTerm]:
    return list(db.scalars(select(ProjectTerm).where(ProjectTerm.project_id == project.id,
                                                     ProjectTerm.kind.in_(TABLE_KINDS))
                           .order_by(ProjectTerm.kind.desc(), ProjectTerm.id)))


def prompt_block(db: Session, project: Project, dcode: str | None = None) -> str:
    """交给起草 Agent 的术语表与关键数字表（每次按 D1、D3 当前正文现算；D1、D3 自己起草时不给），
    后接项目口径摘要（六期 A223，每份都给）。"""
    tone = voice.prompt_block(db, project)
    if dcode in SOURCES:
        return tone
    rows = extract(db, project)       # 只读，不在起草中途写库
    if not rows:
        return tone
    terms = [r for r in rows if r.kind == "term"][:MAX_ROWS]
    nums = [r for r in rows if r.kind == "number"][:MAX_ROWS]
    lines = ["# 本项目术语表与关键数字表（从 D1 启动包、D3 事实清单自动建，起草时必须一致）",
             "称呼客户部门、系统一律用下表的名称；涉及下表的人数、金额、时限，数字与下表一致；确需不同（如目标值）要写明是目标或建议。"]
    if terms:
        lines.append("术语：" + "；".join(f"{r.name}（{r.category}{'，全称 ' + r.value if r.value else ''}）" for r in terms))
    if nums:
        lines.append("关键数字：" + "；".join(f"{r.name} {r.value}（{r.category}，来自 {r.source}）" for r in nums))
    return "\n".join(lines) + (f"\n\n{tone}" if tone else "")


# ---- 签署前比对 ----

@dataclass
class Issue:
    subject: str
    title: str
    reason: str
    options: list[str]
    seq: int


def check(db: Session, project: Project, d: Deliverable) -> list[Issue]:
    if d.code not in CHECKED:
        return []
    rows = build(db, project)
    nums = {r.name: r for r in rows if r.kind == "number"}
    names = {r.name for r in rows if r.kind == "term"} | {r.value for r in rows if r.kind == "term" and r.value}
    terms = [r for r in rows if r.kind == "term" and r.category in ("部门", "系统")]
    out: list[Issue] = []
    seen: set[str] = set()
    from . import multifile                    # #2273：多文件交付件的文件名来自产品配置，不是正文写法，不比对
    files = sorted((r.title for r in multifile.rows(db, project, d.code) if r.title), key=len, reverse=True)
    for seq, text in _texts(db, project, d.code):
        for t in files:
            text = text.replace(t, "")
        for label, _cat, value in numbers_in(text):
            r = nums.get(label)
            key = f"num:{label}"
            if r is None or r.value == value or key in seen:
                continue
            seen.add(key)
            out.append(Issue(f"{d.code}:{key}"[:64], f"{d.code} 第 {seq} 章“{label}”写 {value}，{r.source} 是 {r.value}",
                             f"关键数字表（来自 {r.source}）：{label} {r.value}；本章写 {value}", [f"按表改为 {r.value}", "这里的数字也对，保留"],
                             seq))
        for name, cat in terms_in(text):
            if name in names or f"term:{name}" in seen:
                continue
            best = max(((difflib.SequenceMatcher(None, name, t.name).ratio(), t) for t in terms if t.category == cat),
                       default=(0.0, None), key=lambda x: x[0])
            if best[1] is None or best[0] < SIMILAR or abs(len(name) - len(best[1].name)) > 2:
                continue
            seen.add(f"term:{name}")
            t = best[1]
            out.append(Issue(f"{d.code}:term:{name}"[:64], f"{d.code} 第 {seq} 章称“{name}”，术语表是“{t.name}”",
                             f"术语表（来自 {t.source}）：{t.name}（{t.category}）", [f"按表改为“{t.name}”", "这是另一个，保留"],
                             seq))
    return out


def raise_cards(db: Session, actor: str, project: Project, d: Deliverable) -> int:
    """提交签署前调用：比对出卡（同一处处理过的不再出），返回新出的卡数。调用方提交。"""
    from . import loops
    issues = check(db, project, d)
    sent = 0
    for i in issues[:MAX_CARDS]:
        _, new = loops.platform_card(db, project, KIND, i.subject, i.title, i.options, "A", i.reason,
                                     "选 A：该章标“需更新”，按表改写后才能提交签署；选 B：保留，这处不再提示",
                                     actor, deliverable=d.code, section=i.seq, once=True)
        sent += int(new)
    if issues:
        audit.record(db, actor="platform", action="deliverable.consistency_check", result="flagged",
                     project_code=project.code, deliverable=d.code, issues=len(issues), cards=sent)
    return sent


def open_cards(db: Session, d: Deliverable) -> int:
    return len(db.scalars(select(Confirmation.id).where(Confirmation.project_id == d.project_id,
                                                        Confirmation.kind == KIND, Confirmation.status == "open",
                                                        Confirmation.deliverable_code == d.code)).all())


def gate_reason(db: Session, d: Deliverable) -> str:
    n = open_cards(db, d) if d.code in CHECKED else 0
    return f"一致性核对还有 {n} 张卡未处理（与术语表、关键数字表不一致）" if n else ""


def on_card_resolved(db: Session, user: User, c: Confirmation) -> None:
    """选 A：该章标“需更新”（改写后清除，门禁放行）。选 B 不动。"""
    if c.kind != KIND or c.choice != "A" or c.section_seq is None:
        return
    d = deliverables.get_deliverable(db, c.project, c.deliverable_code)
    s = deliverables.get_section(d, c.section_seq) if d else None
    if s is not None and d.status != "signed":
        s.stale_reason, s.stale_at = STALE, utcnow()
        audit.record(db, actor=user.username, action="deliverable.consistency_fix", result="allowed",
                     project_code=c.project.code, deliverable=d.code, section=s.seq, confirmation_id=c.id)
        db.commit()


def delete_for_project(db: Session, project_id: int) -> int:
    return db.execute(delete(ProjectTerm).where(ProjectTerm.project_id == project_id)).rowcount or 0
