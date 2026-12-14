"""D6 制度包清单页（六期 A116，框架 v0.3 ⑯、示意 36）：在五期 A61 本次文件清单之上的视图与动作，不建表、不迁移。

1. 清单（view）：逐份来源（制度库母版 / 制度库基线 / 定制增加）、状态、客户批注数、四件套校验；制度库里没纳入的基线文件
   列为“可从制度库加”。四件套（流程图、RACI 矩阵、表单清单、度量指标）按 solution-policy-designer 模式 D：
   二级“办法”必须配齐，其他层级只提示缺项；表单以起草结果 meta.forms 或正文提到表单为准。
2. 增删改名：加（从制度库按 file_key，或自定文件名）、删（必须写理由，理由过机密级检测后附在定制项上）仍走 A61
   multifile.change（记定制项、项目经理确认后生效）；改名直接改清单与对应章标题（已签署 409，重名 409，过机密级检测）。
3. 超合同份数：合同份数取合同要点卡（A100 / A32，最新已核对卡）“交付件”里“制度……N 份”；本次份数 = 纳入且要起草的
   文件 + 待确认的增加 − 待确认的去掉。超出时清单页提示，并自动起一张变更单候选（requirements.save_change_orders，
   来源“制度清单”，项目经理在需求页处理、提交客户，A122 消费）；未处理的候选只保留一张，份数变了改写它。
4. 导入客户批注 Word（import_comments）：按导出时的章标题“序号　标题”把每条批注挂到那份制度；严格保护拒收（同 A44）。
   批注先过机密级检测（命中整份拒收，只报类别）。批注提出改时限等数字（“……改为 N 小时”）而其他交付件当前正文对同一事项
   写的是别的数字的，判为“与其他交付件冲突”留人定（decide：按客户改并标需同步的交付件 / 保留原文）；其余批注按份排后台任务
   policy_pack.revise，Agent 经 agents/call.py 按批注回改整份制度，平台照旧编号写成新版本（doc.generate），
   状态变“按批注回改待你审”；人审过（mark reviewed）或客户认可（mark client_ok）后更新状态。
批注原文是项目区内容，只存在本份文件清单行的 meta.comments 里（删除项目时随清单删除），不进审计、不进任务参数；
审计只记 file_key、条数、状态和文件哈希。只写差距分析、符合性初判、整改建议，不出具测评、认证结论。
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, NoReturn

from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import SessionLocal, utcnow
from ..core.permissions import membership
from ..models import ChangeOrder, Customization, DeliverableFile, Project, User
from ..services import gateway, guard, injection, jobs
from . import deliverables, multifile, requirements
from . import word_return as wr

DCODE = "D6"
JOB_REVISE = "policy_pack.revise"
CO_SOURCE = "制度清单"
MAX_REASON = 200
MAX_COMMENTS = 200
MAX_COMMENT = 500
FOUR = (("流程图", re.compile(r"流程")), ("RACI 矩阵", re.compile(r"RACI|职责分工")),
        ("表单清单", re.compile(r"表单")), ("度量指标", re.compile(r"度量|指标|KPI")))
FOUR_REQUIRED = ("办法",)
_CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_LIMIT_IN_CONTRACT = re.compile(r"制度[^，。；;、\d一二两三四五六七八九十]{0,10}([\d]+|[一二两三四五六七八九十]+)\s*份")
_UNIT = r"(分钟|小时|个工作日|工作日|天|日|周|月)"
_ASK = re.compile(r"([一-龥A-Za-z]{2,12}?)(?:时限|时间|周期|频率|频次)?(?:改为|调整为|改成)\s*(\d+)\s*" + _UNIT)
REVISE_RULES = (
    "任务：按客户批注回改《{title}》（层级：{tier}）。逐条落实下面的客户批注，批注没涉及的条款原样保留，不新增与批注无关的要求。\n"
    "输出整份文件，格式同起草（平台据此编号排版，必须遵守）：用 Markdown，每一章以“## 章标题”开头，章标题不写“第几章”；"
    "每章下面一段写一条条款，不写“第几条”。可保留“## 配套表单”“## 对应差距”两章。\n"
    "只写客户代号，不写客户真实名称、人名、口令、IP 等机密级内容；不出具或暗示测评、认证结论。"
)
SOURCE_NAMES = {"master": "制度库 · 公司母版", "baseline": "制度库", "custom": "定制增加"}


class PackError(ValueError):
    def __init__(self, status: int, detail: object) -> None:
        super().__init__(str(detail))
        self.status, self.detail = status, detail


# ---- 合同份数与变更单 ----

def _num(s: str) -> int:
    if s.isdigit():
        return int(s)
    if s.startswith("十"):
        return 10 + _CN.get(s[1:], 0)
    if "十" in s:
        a, _, b = s.partition("十")
        return _CN.get(a, 0) * 10 + _CN.get(b, 0)
    return _CN.get(s, 0)


def contract_limit(text: str) -> int | None:
    """合同要点“交付件”里的制度份数，如“制度文件 3 份及表单”→ 3；没写返回 None。"""
    m = _LIMIT_IN_CONTRACT.search(text or "")
    n = _num(m.group(1)) if m else 0
    return n or None


def _limit(db: Session, project: Project) -> int | None:
    from . import intake
    c = intake.prefill_card(db, project)
    if c is None:
        return None
    return contract_limit(str(((c.fields or {}).get("deliverables") or {}).get("value") or ""))


def _pending(db: Session, project: Project) -> list[Customization]:
    return multifile._file_customizations(db, project, DCODE, ("proposed", "pending_pm"))


def planned_count(rs: list[DeliverableFile], pending: list[Customization]) -> int:
    on = sum(1 for r in rs if r.included and r.action != "保留")
    return on + sum(1 for i in pending if i.action == "add") - sum(1 for i in pending if i.action == "remove")


def _open_order(db: Session, project: Project) -> ChangeOrder | None:
    return db.scalar(select(ChangeOrder).where(ChangeOrder.project_id == project.id, ChangeOrder.source == CO_SOURCE,
                                               ChangeOrder.status.in_(requirements.OPEN)).order_by(ChangeOrder.id))


def over_contract(db: Session, project: Project, rs: list[DeliverableFile] | None = None) -> dict:
    rs = multifile.rows(db, project, DCODE) if rs is None else rs
    limit, n = _limit(db, project), planned_count(rs, _pending(db, project))
    over = limit is not None and n > limit
    o = _open_order(db, project)
    return {"limit": limit, "count": n, "over": over, "change_order": o.id if o else None,
            "text": f"本次制度 {n} 份，超出合同约定 {limit} 份，已起变更单候选，项目经理在需求页提交客户" if over else ""}


def sync_change_order(db: Session, user: User, project: Project) -> dict:
    """超出合同份数时起（或改写）一张变更单候选；不提交。"""
    st = over_contract(db, project)
    if not st["over"]:
        return st
    request = f"D6 制度包 {st['count']} 份，超出合同约定 {st['limit']} 份（多 {st['count'] - st['limit']} 份）"
    o = _open_order(db, project)
    if o is None:
        orders = [{"request": request, "affects": [DCODE], "weeks": None, "commercial": True}]
        requirements.save_change_orders(db, user, project, orders, CO_SOURCE)
        st["change_order"] = orders[0]["id"]
    elif o.status == "draft" and o.request != request:
        o.request = request
    return st


# ---- 清单视图 ----

def _require(db: Session, project: Project) -> None:
    if multifile.baseline(db, project, DCODE) is None:
        raise PackError(404, "本项目的 D6 不是制度包（产品没有配制度文件基线）")


def _rows(db: Session, user: User | None, project: Project) -> list[DeliverableFile]:
    rs = multifile.rows(db, project, DCODE)
    if not rs and user is not None:
        rs = multifile.build(db, user, project, DCODE)
    return rs


def _body(db: Session, project: Project, f: DeliverableFile) -> str:
    d = deliverables.get_deliverable(db, project, DCODE)
    s = deliverables.get_section(d, f.section_seq) if d is not None and f.section_seq else None
    v = deliverables.get_version(s) if s is not None else None
    return v.body if v is not None else ""


def four_piece(f: DeliverableFile, body: str) -> dict | None:
    """四件套校验；还没正文返回 None。"""
    if not body:
        return None
    have_forms = bool((f.meta or {}).get("forms"))
    missing = [n for n, rx in FOUR if not (rx.search(body) or (n == "表单清单" and have_forms))]
    required = f.tier in FOUR_REQUIRED
    return {"required": required, "missing": missing, "ok": not missing or not required}


def _comments(f: DeliverableFile) -> list[dict]:
    return [dict(c) for c in (f.meta or {}).get("comments") or []]   # 复制：JSON 列原地改不会被记为变更


def _state(f: DeliverableFile, comments: list[dict]) -> tuple[str, str]:
    meta = f.meta or {}
    if meta.get("client_ok"):
        return "client_ok", "客户已认可"
    if any(c["state"] == "revising" for c in comments):
        return "revising", "按批注回改中"
    if any(c["state"] == "revised" for c in comments) and not meta.get("reviewed"):
        return "revised", "按批注回改待你审"
    if any(c["state"] == "failed" for c in comments):
        return "failed", "按批注回改失败"
    if any(c["state"] == "conflict" for c in comments):
        return "conflict", "批注待你定"
    if meta.get("reviewed"):
        return "reviewed", "回改已审"
    if f.status in ("drafted", "manual"):
        return f.status, "草稿" if f.status == "drafted" else multifile.STATUS_NAMES["manual"]
    return f.status, multifile.STATUS_NAMES.get(f.status, "")


def _source(f: DeliverableFile) -> str:
    if f.origin == "custom":
        return SOURCE_NAMES["custom"]
    return f"{SOURCE_NAMES['master']}（{f.master}）" if f.master else SOURCE_NAMES["baseline"]


def _comment_out(c: dict) -> dict:
    return {k: c.get(k) for k in ("id", "text", "anchor", "state", "conflict", "sync")}


def view(db: Session, user: User, project: Project) -> dict:
    """清单页。清单还没建时（还没起草、没增删）按当前条件给预览，不写库；增删改等动作会先建清单。"""
    base = multifile.baseline(db, project, DCODE)
    if base is None:
        raise PackError(404, "本项目的 D6 不是制度包（产品没有配制度文件基线）")
    rs = multifile.rows(db, project, DCODE)
    built = bool(rs)
    if not built:
        rs = [DeliverableFile(origin="baseline", status="pending", meta={}, customization_id=None,
                              **{k: v for k, v in p.items() if k != "position"})
              for p in multifile.preview(db, project, base, multifile.context(db, project))]
    files, library = [], []
    for f in rs:
        if not (f.included and f.action != "保留"):
            if f.origin == "baseline":
                library.append({"file_key": f.file_key, "tier": f.tier, "title": f.title, "action": f.action,
                                "reason": f.reason})
            continue
        cs = _comments(f)
        state, name = _state(f, cs)
        files.append({"id": f.id, "file_key": f.file_key, "tier": f.tier, "title": f.title, "action": f.action,
                      "source": _source(f), "status": state, "status_name": name, "section": f.section_seq,
                      "comments": {"total": len(cs), "revised": sum(c["state"] == "revised" for c in cs),
                                   "conflict": sum(c["state"] == "conflict" for c in cs)},
                      "conflicts": [_comment_out(c) for c in cs if c["state"] == "conflict"],
                      "four_piece": four_piece(f, _body(db, project, f))})
    pending = [{"id": i.id, "action": i.action, "title": i.section_title} for i in _pending(db, project)]
    return {"deliverable": DCODE, "built": built, "files": files, "library": library, "pending": pending,
            "contract": over_contract(db, project, rs)}


# ---- 增删改名 ----

def _signed_guard(db: Session, project: Project) -> None:
    d = deliverables.require_deliverable(db, project, DCODE)
    if d.status == "signed":
        raise PackError(409, "D6 已签署，不能再改制度清单")


def add(db: Session, user: User, project: Project, file_key: str = "", title: str = "", tier: str = "",
        action: str = "新建") -> dict:
    """从制度库加（file_key）或自定文件名加；走 A61 定制项、项目经理确认后生效。"""
    _require(db, project)
    rs = _rows(db, user, project)
    if file_key:
        f = next((r for r in rs if r.file_key == file_key and r.origin == "baseline"), None)
        if f is None or (f.included and f.action != "保留"):
            raise PackError(404, "制度库里没有这份可加的文件")
        title, tier, action = f.title, f.tier, ("修订" if f.action == "保留" else f.action)
    try:
        items = multifile.change(db, user, project, DCODE, [{"title": title, "tier": tier, "action": action}], [])
    except multifile.FilesError as e:
        raise PackError(e.status, e.detail) from e
    st = sync_change_order(db, user, project)
    db.commit()
    return {"items": [{"id": i.id, "action": i.action, "title": i.section_title} for i in items], "contract": st}


def remove(db: Session, user: User, project: Project, file_id: int, reason: str) -> dict:
    reason = (reason or "").strip()
    if not reason or len(reason) > MAX_REASON:
        raise PackError(422, f"删掉一份制度要写理由（不超过 {MAX_REASON} 字）")
    if (hit := guard.check(reason)).blocked:
        audit.record(db, actor=user.username, action="policy_pack.remove", result="blocked", project_code=project.code,
                     reason_categories=hit.labels())
        db.commit()
        raise PackError(422, f"理由命中机密级检测（{hit.labels()}），未保存")
    _require(db, project)
    _rows(db, user, project)
    try:
        items = multifile.change(db, user, project, DCODE, [], [file_id])
    except multifile.FilesError as e:
        raise PackError(e.status, e.detail) from e
    for i in items:
        i.text = f"{i.text}；理由：{reason}"
    audit.record(db, actor=user.username, action="policy_pack.remove", result="allowed", project_code=project.code,
                 customization=[i.id for i in items], reason_length=len(reason))
    st = sync_change_order(db, user, project)
    db.commit()
    return {"items": [{"id": i.id, "action": i.action, "title": i.section_title} for i in items], "contract": st}


def rename(db: Session, user: User, project: Project, file_id: int, title: str) -> dict:
    title = (title or "").strip().strip("《》")
    if not title or len(title) > multifile.MAX_TITLE:
        raise PackError(422, f"文件名不能为空、不超过 {multifile.MAX_TITLE} 字")
    _require(db, project)
    _signed_guard(db, project)
    rs = _rows(db, user, project)
    f = next((r for r in rs if r.id == file_id), None)
    if f is None:
        raise PackError(404, "制度清单里没有这份文件")
    if any(r.title == title and r.id != f.id for r in rs):
        raise PackError(409, f"《{title}》已在制度清单里")
    if (hit := guard.check(title)).blocked:
        audit.record(db, actor=user.username, action="policy_pack.rename", result="blocked", project_code=project.code,
                     file=f.file_key, reason_categories=hit.labels())
        db.commit()
        raise PackError(422, f"文件名命中机密级检测（{hit.labels()}），未保存")
    d = deliverables.require_deliverable(db, project, DCODE)
    s = deliverables.get_section(d, f.section_seq) if f.section_seq else None
    if s is not None and s.title == f.title:
        s.title = title
    f.title, f.updated_at = title, utcnow()
    audit.record(db, actor=user.username, action="policy_pack.rename", result="allowed", project_code=project.code,
                 file=f.file_key, section=f.section_seq)
    db.commit()
    return {"id": f.id, "title": f.title}


def mark(db: Session, user: User, project: Project, file_id: int, state: str) -> dict:
    """人审过按批注回改的稿（reviewed）、客户认可（client_ok）。"""
    if state not in ("reviewed", "client_ok"):
        raise PackError(422, "状态只能是 reviewed（回改已审）或 client_ok（客户已认可）")
    _require(db, project)
    f = next((r for r in multifile.rows(db, project, DCODE) if r.id == file_id and r.included), None)
    if f is None:
        raise PackError(404, "制度清单里没有这份文件")
    cs = _comments(f)
    if state == "reviewed" and not any(c["state"] == "revised" for c in cs):
        raise PackError(409, "这份制度没有待审的批注回改")
    if any(c["state"] in ("revising", "conflict") for c in cs):
        raise PackError(409, "还有批注在回改或待你定，处理完再标")
    f.meta = {**(f.meta or {}), state: True}
    f.updated_at = utcnow()
    audit.record(db, actor=user.username, action="policy_pack.mark", result="allowed", project_code=project.code,
                 file=f.file_key, state=state)
    db.commit()
    return {"id": f.id, "status": _state(f, cs)[0]}


# ---- 导入客户批注 Word ----

def read_comments(doc) -> list[dict]:
    """Word 批注 → [{id, text, anchor, heading}]，heading 是批注所在的“序号　标题”章标题（去掉序号）。"""
    texts = {str(c.comment_id): (c.text or "").strip() for c in doc.comments}
    out: list[dict] = []
    heading = ""
    for child in doc.element.body.iterchildren():
        if child.tag != qn("w:p"):
            continue
        p = Paragraph(child, doc)
        line = p.text.strip()
        if wr._SECTION_HEAD.match(line):
            heading = wr._SECTION_HEAD.sub("", line).strip()
            continue
        for el in child.iter(qn("w:commentRangeStart")):
            cid = el.get(qn("w:id"))
            if cid in texts and texts[cid]:
                out.append({"id": f"W{cid}", "text": texts[cid][:MAX_COMMENT], "anchor": line[:200],
                            "heading": heading})
    return out


def conflicts_with(db: Session, project: Project, text: str) -> dict | None:
    """批注要把某事项改成 N 单位，而其他交付件当前正文对同一事项写的数字不同 → {deliverable, current, ask}。"""
    from . import runs
    m = _ASK.search(text)
    if not m:
        return None
    key, ask = m.group(1), f"{m.group(2)} {m.group(3)}"
    rx = re.compile(re.escape(key) + r"[^。；;\n]{0,15}?(\d+)\s*" + _UNIT)
    for d in sorted(project.deliverables, key=lambda x: x.code):
        if d.code == DCODE:
            continue
        hit = rx.search(runs._deliverable_text(db, project, d.code))
        if hit and (hit.group(1), hit.group(2)) != (m.group(2), m.group(3)):
            return {"deliverable": d.code, "current": f"{hit.group(1)} {hit.group(2)}", "ask": ask, "subject": key}
    return None


def import_comments(db: Session, user: User, project: Project, data: bytes) -> dict:
    sha = hashlib.sha256(data).hexdigest()[:16]

    def refuse(reason: str, status: int, detail: str) -> NoReturn:
        audit.record(db, actor=user.username, action="policy_pack.comments_import", result="blocked",
                     project_code=project.code, reason=reason, size=len(data), file_sha=sha)
        db.commit()
        raise PackError(status, detail)

    _require(db, project)
    if project.tier == "strict":
        refuse("strict_tier", 422, "严格保护项目不收客户批注 Word：批注稿留在客户现场，按占位符在平台里改")
    d = deliverables.require_deliverable(db, project, DCODE)
    if d.status == "signed":
        refuse("signed", 409, "D6 已签署，不能再按批注回改")
    try:
        doc = wr._open(data)
    except wr.WordReturnError as e:
        refuse("bad_file", e.status, str(e.detail))
    found = read_comments(doc)[:MAX_COMMENTS]
    if not found:
        refuse("no_comments", 422, "这份 Word 里没有批注")
    if (hit := guard.check("\n".join(c["text"] for c in found))).blocked:
        refuse("guard", 422, f"批注命中机密级检测（{hit.labels()}），整份未导入")
    by_title = {r.title: r for r in multifile.rows(db, project, DCODE) if r.included and r.action != "保留"}
    touched: dict[int, DeliverableFile] = {}
    unmatched = 0
    for c in found:
        f = by_title.get(c.pop("heading"))
        if f is None:
            unmatched += 1
            continue
        cs = _comments(f)
        if any(x["text"] == c["text"] and x["anchor"] == c["anchor"] for x in cs):
            continue                                    # 同一份批注稿重复导入
        clash = conflicts_with(db, project, c["text"])
        c["id"] = f"{c['id']}-{len(cs) + 1}"
        c["state"], c["conflict"], c["sync"] = ("conflict", clash, None) if clash else ("revising", None, None)
        f.meta = {**(f.meta or {}), "comments": cs + [c], "reviewed": False, "client_ok": False}
        touched[f.id] = f
    queued = 0
    for f in touched.values():
        if any(c["state"] == "revising" for c in _comments(f)):
            _enqueue(db, user, project, f)
            queued += 1
    audit.record(db, actor=user.username, action="policy_pack.comments_import", result="allowed",
                 project_code=project.code, comments=len(found), unmatched=unmatched, files=len(touched),
                 queued=queued, size=len(data), file_sha=sha)
    db.commit()
    return {"comments": len(found), "unmatched": unmatched, "files": len(touched), "queued": queued,
            "conflicts": sum(c["state"] == "conflict" for f in touched.values() for c in _comments(f))}


def decide(db: Session, user: User, project: Project, file_id: int, comment_id: str, choice: str) -> dict:
    """与其他交付件冲突的批注由人定：client 按客户改（排回改，标需同步的交付件）/ keep 保留原文。"""
    if choice not in ("client", "keep"):
        raise PackError(422, "只能选 client（按客户改）或 keep（保留原文）")
    _require(db, project)
    f = next((r for r in multifile.rows(db, project, DCODE) if r.id == file_id and r.included), None)
    cs = _comments(f) if f is not None else []
    c = next((x for x in cs if x["id"] == comment_id and x["state"] == "conflict"), None)
    if f is None or c is None:
        raise PackError(404, "没有这条待你定的批注")
    if choice == "client":
        c["state"], c["sync"] = "revising", (c.get("conflict") or {}).get("deliverable")
    else:
        c["state"] = "kept"
    f.meta = {**(f.meta or {}), "comments": cs}
    if choice == "client":
        _enqueue(db, user, project, f)
    audit.record(db, actor=user.username, action="policy_pack.comment_decide", result="allowed",
                 project_code=project.code, file=f.file_key, comment=comment_id, choice=choice)
    db.commit()
    return {"id": f.id, "comment": comment_id, "state": c["state"], "sync": c.get("sync")}


def _enqueue(db: Session, user: User, project: Project, f: DeliverableFile) -> None:
    from . import runs
    db.flush()
    jobs.enqueue(db, JOB_REVISE, {"file_id": f.id, "actor": user.username}, created_by=user.username,
                 project_code=project.code, max_attempts=runs.MAX_ATTEMPTS)


# ---- 后台：Agent 按批注回改 ----

def _set(f: DeliverableFile, ids: set[str], state: str, error: str = "") -> None:
    cs = _comments(f)
    for c in cs:
        if c["id"] in ids:
            c["state"] = state
            if error:
                c["error"] = error
    f.meta = {**(f.meta or {}), "comments": cs}


def revise(db: Session, user: User, project: Project, f: DeliverableFile) -> int:
    """把这份制度状态为 revising 的批注交给 Agent 回改，写成新版本。返回处理的批注条数。"""
    from ..agents import call, runtime, tools
    todo = [c for c in _comments(f) if c["state"] == "revising"]
    if not todo:
        return 0
    step = multifile._step(db, project, DCODE)
    agent = step.agent if step else multifile.FALLBACK_AGENT
    body = _body(db, project, f)
    if not body:
        raise multifile._Failed("这份制度还没有正文，先起草再按批注回改")
    try:
        doc = runtime.ready_doc(db, agent)
        card = runtime.project_card(db, user, agent, project.code)
    except runtime.AgentNotReady as e:
        raise multifile._Failed("Agent 暂不可用") from e
    except tools.ToolError as e:
        raise multifile._Failed(f"工具调用被拒绝（{e.status}）") from e
    notes = "\n".join(f"- 批注 {c['id']}（批在：{c['anchor'][:80]}）：{c['text']}" for c in todo)
    message = "\n\n".join((REVISE_RULES.format(title=f.title, tier=f.tier or "未定"),
                           injection.as_data("本份制度当前正文", body), injection.as_data("客户批注", notes)))
    try:
        c = call.call(db, agent, message, actor=user.username, doc=doc, project=project, level=doc.level,
                      system=runtime.system_prompt(doc, card, "")).completion
    except gateway.BlockedError as e:
        raise multifile._Failed("输入命中机密级内容，未发往模型") from e
    except gateway.ExternalModelForbidden as e:
        raise multifile._Failed("当前配置不允许把本项目发往外部模型") from e
    except gateway.GatewayError as e:
        raise multifile._Retry("模型暂不可用") from e
    if c.demo:
        raise multifile._Failed("未配置大模型")
    if (hit := guard.check(c.text)).blocked:
        raise multifile._Failed(f"模型输出命中机密级内容（{hit.labels()}），未保存")
    from . import runs
    try:
        chapters, forms, gaps = multifile.parse_file(c.text, f.title)
    except runs.StepRetry as e:
        raise multifile._Retry("模型输出格式不对") from e
    if not chapters:
        raise multifile._Failed("模型输出没有条款")
    new = multifile.render_file(chapters)
    if new.strip() != body.strip():
        try:
            tools.invoke(db, user, agent, "doc.generate",
                         {"action": "write", "deliverable": DCODE, "section": f.section_seq, "body": new,
                          "note": f"按客户批注回改（{len(todo)} 条）"}, project.code)
        except tools.ToolError as e:
            raise multifile._Failed(f"写入被拒绝（{e.status}）") from e
    db.refresh(f)
    _set(f, {x["id"] for x in todo}, "revised")
    meta = dict(f.meta or {})
    if forms:
        meta["forms"] = forms
    if gaps:
        meta["gaps"] = gaps
    f.meta = {**meta, "reviewed": False}
    return len(todo)


@jobs.handler(JOB_REVISE)
def _revise_job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        f = db.get(DeliverableFile, int(payload["file_id"]))
        project = db.get(Project, f.project_id) if f is not None else None
        if f is None or project is None or project.deleted_at is not None:
            return
        user = db.scalar(select(User).where(User.username == str(payload.get("actor") or "")))
        ids = {c["id"] for c in _comments(f) if c["state"] == "revising"}
        n, err = 0, ""
        try:
            if user is None or not user.is_active or membership(db, project.id, user.id) is None:
                raise multifile._Failed("发起人已不是项目成员或账号已停用")
            n = revise(db, user, project, f)
        except multifile._Retry as e:
            db.rollback()
            if ctx.attempt < multifile.MAX_ATTEMPTS:
                raise jobs.JobError(str(e)) from e
            err = str(e)
        except (multifile._Failed, deliverables.DeliverableError) as e:
            db.rollback()
            err = str(e) if isinstance(e, multifile._Failed) else f"写入被拒绝（{e.status}）"
        if err:
            db.refresh(f)
            _set(f, ids, "failed", err[:200])
        f.updated_at = utcnow()
        audit.record(db, actor="worker", action="policy_pack.revise", result="allowed" if not err else "failed",
                     project_code=project.code, file=f.file_key, comments=n or len(ids), reason=err or None)
        db.commit()


def summary(db: Session, project: Project) -> dict[str, Any]:
    """给 A117 / A122 用：份数、合同份数、待审回改与待你定批注数。"""
    rs = [r for r in multifile.rows(db, project, DCODE) if r.included and r.action != "保留"]
    cs = [c for r in rs for c in _comments(r)]
    return {"files": len(rs), "comments": len(cs), "conflicts": sum(c["state"] == "conflict" for c in cs),
            "to_review": sum(1 for r in rs if _state(r, _comments(r))[0] == "revised"),
            "contract": over_contract(db, project)}

