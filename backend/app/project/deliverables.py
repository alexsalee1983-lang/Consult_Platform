"""交付件分章节与版本（M3 第 ② 个 PR）。

交付件（D1～D8）按章节存储：先写大纲（章节标题和顺序），再逐章写正文。每次写正文都新建一个版本，
旧版本保留（只追加），可以按版本查看和对比。Agent 经工具 doc.generate 写，顾问经接口改，两者走同一套规则：

1. 严格保护项目（M4 ④b）：交付件是占位符版本，只能基于摘要卡；正文和标题除机密级检测外还按摘要卡规则检查
   （机构名、人名、联系方式、网络标识、系统名、原话，见 app/project/cards.py placeholder_problems），命中不保存；
   来源标注写摘要卡编号 [S-02]，核对未撤下的摘要卡。顾问回到客户现场用现场工具按本地对照表回填真名。
2. 已签署的交付件不能再改；待签署（review）时改了内容，状态回到起草中（签署流程见 app/project/quality.py）。
3. 正文和章节标题先过机密级检测（guard），命中则不保存，只写审计（命中类别）。
4. 来源标注（公共规范 4.1）：正文里用方括号标注来源——客户证据 [I-02] [I-02-05] [D-12] [O-05]、
   知识库条目 [L4-OPS-GEN-REF-001]（含依据引用【依据：…｜L4-…】）、模型推断 [推断]。写入时逐个核对：
   证据编号要在本项目里存在，知识库条目要已发布且未下线。核对不上的不拒绝保存（草稿允许先写后补），
   但会列在 unresolved 里，界面和质量评审据此提示。
5. 并发：写入时可带 base_version（基于哪个版本改的），与当前版本不一致返回冲突，避免互相覆盖。

审计只记项目、交付件编号、章节号、版本号、字数、摘要哈希和来源计数，不记正文和章节标题。
"""
from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..kb import refs as kb_refs_svc
from ..kb.meta import LAYERS
from ..models import Deliverable, DeliverableSection, Evidence, KbItem, Project, SectionVersion, User
from ..services import gateway, guard
from . import cards
from . import evidence as evidence_svc
from . import judgment
from . import provenance
from ..core.errors import EditConflict, ServiceError, check_rev

MAX_SECTIONS = 50
MAX_TITLE = 200
MAX_BODY_CHARS = 50_000
MAX_NOTE = 200
READ_CHARS = 20_000                 # 工具一次最多返回的正文字数，超出的用 offset 分段取
PLACEHOLDER_HINT = "严格保护交付件是占位符版本：用【客户】【人员1】【系统A】等占位符，不写真名、IP、系统名和原话"

_EVIDENCE_REF = re.compile(r"\[((?:I|D|O|S)-\d{2,4})(-\d{1,3})?\]")
_INFERRED = re.compile(r"\[(?:推断|模型推断)\]")


class DeliverableError(ServiceError, ValueError):
    summary = "被拒绝"


class SectionConflict(EditConflict, DeliverableError):
    """#1780（总成附录 F.4）：段落级乐观锁冲突，detail 与前端冲突条对齐（谁、何时、字段）；仍是 DeliverableError，
    各调用方原有的捕获照旧生效。"""


def version_by(v: SectionVersion) -> str:
    return f"Agent {v.agent_code}（{v.author} 发起）" if v.agent_code else v.author


def version_source(v: SectionVersion) -> str:
    """版本来源（总成附录 F.4：人 / Agent / 导入 / 会议 / 事实确认表）：段落只有 Agent 写入与人手改两类。"""
    return "agent" if v.agent_code else "user"


@dataclass
class WriteResult:
    section: DeliverableSection
    version: SectionVersion


# ---- 查找 ----

def get_deliverable(db: Session, project: Project, code: str) -> Deliverable | None:
    code = (code or "").strip().upper()
    return db.scalar(select(Deliverable).where(Deliverable.project_id == project.id, Deliverable.code == code))


def require_deliverable(db: Session, project: Project, code: str) -> Deliverable:
    d = get_deliverable(db, project, code)
    if d is None:
        raise DeliverableError(404, "交付件不存在（编号为 D1～D8）")
    return d


def get_section(d: Deliverable, seq: int) -> DeliverableSection | None:
    return next((s for s in d.sections if s.seq == seq), None)


def require_section(d: Deliverable, seq: int) -> DeliverableSection:
    s = get_section(d, seq)
    if s is None:
        raise DeliverableError(404, f"第 {seq} 章不存在，请先写大纲")
    return s


def get_version(s: DeliverableSection, version: int | None = None) -> SectionVersion | None:
    want = s.current_version if version is None else version
    return next((v for v in s.versions if v.version == want), None)


# ---- 来源标注 ----

def parse_sources(db: Session, project: Project, body: str) -> dict:
    """解析正文里的来源标注并核对。返回：
    {"evidence": [{"ref", "code", "found"}], "knowledge": [{"ref", "found", "layer", "layer_name", "doc_id"（可选）}],
     "inferred": 次数, "counts": {"evidence", "knowledge", "inferred"}, "unresolved": [标注]}"""
    ev_refs: dict[str, str] = {}
    for m in _EVIDENCE_REF.finditer(body):
        ev_refs.setdefault(m.group(1) + (m.group(2) or ""), m.group(1))
    kb_refs = kb_refs_svc.extract_refs(body)
    codes = set(ev_refs.values())
    existing = set(db.scalars(select(Evidence.code).where(Evidence.project_id == project.id,
                                                          Evidence.code.in_(codes)))) if codes else set()
    if any(c.startswith("S-") for c in codes):     # 严格保护摘要卡（撤下的不算）
        existing |= cards.active_card_codes(db, project) & codes
    resolved = kb_refs_svc.resolve(db, kb_refs) if kb_refs else {}
    layers = {ref: r.layer for ref, r in resolved.items() if r.usable}
    evidence = [{"ref": ref, "code": code, "found": code in existing} for ref, code in ev_refs.items()]
    # ref 存正文里写的原样编号；doc_id（可选，B15）记解析到的现行编号，旧记录没有这个字段，读时现场解析
    knowledge = [{"ref": ref, "found": ref in layers, "layer": layers.get(ref, ""),
                  "layer_name": LAYERS.get(layers.get(ref, ""), ""),
                  **({"doc_id": resolved[ref].doc_id} if ref in resolved else {})} for ref in kb_refs]
    inferred = len(_INFERRED.findall(body))
    # 六期 B67：挂控制项——由引用上的条目带出（顾问不手填），换版定位与反查用
    ids = {r.item_id for r in resolved.values() if r.usable}
    controls = sorted({c for cs in db.scalars(select(KbItem.control_ids).where(KbItem.id.in_(ids))) for c in cs or []})         if ids else []
    return {"evidence": evidence, "knowledge": knowledge, "inferred": inferred, "controls": controls,
            "counts": {"evidence": len(evidence), "knowledge": len(knowledge), "inferred": inferred},
            "unresolved": [x["ref"] for x in evidence + knowledge if not x["found"]]}


# ---- 写入规则 ----

def _check_writable(db: Session, user: User, project: Project, d: Deliverable, action: str) -> None:
    reason = None
    if d.status == "signed":
        reason, status, detail = "signed", 409, f"{d.code} 已签署，不能再修改"
    elif project.tier == "strict" and cards.active_consent(db, project) is None:
        reason, status, detail = "no_consent", 422, ("严格保护项目没有有效的客户书面同意（未登记或已撤回），"
                                                     "平台不收交付件内容，工作在客户现场完成")
    if reason:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     deliverable=d.code, reason=reason)
        raise DeliverableError(status, detail)


def _guard(db: Session, user: User, project: Project, d: Deliverable, action: str, text: str, **meta) -> None:
    result = guard.check(text)
    if result.blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     deliverable=d.code, reason="guard", categories=sorted({f.kind for f in result.findings}), **meta)
        raise DeliverableError(422, {"blocked": True, "summary": f"{result.summary()}，没有保存",
                                     "findings": [{"kind": f.kind, "label": f.label, "excerpt": f.excerpt}
                                                  for f in result.findings[:10]]})


def _placeholders(db: Session, user: User, project: Project, d: Deliverable, action: str, text: str, **meta) -> None:
    """严格保护：占位符检查（M4 ④b）。命中不保存，只记类别。"""
    if project.tier != "strict":
        return
    kinds = cards.placeholder_problems(text)
    if kinds:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     deliverable=d.code, reason="placeholder", categories=kinds, **meta)
        raise DeliverableError(422, {"blocked": True, "summary": f"严格保护内容含{'、'.join(kinds)}，没有保存。"
                                                                 f"{PLACEHOLDER_HINT}", "kinds": kinds})


def _touch(d: Deliverable, user: User) -> None:
    d.revision += 1
    d.updated_at = utcnow()
    d.updated_by = user.username
    if d.status in ("not_started", "review"):    # 待签署时改了内容：提交作废，要重新评审、重新提交（M3 ⑤）
        d.status = "drafting"


def set_outline(db: Session, user: User, project: Project, d: Deliverable, titles: list[str],
                agent_code: str = "", base_rev: int | None = None) -> Deliverable:
    """设置大纲：titles 是完整的章节标题列表（按顺序）。已有的章按位置改标题，多出的新建；
    缩短大纲时，被去掉的章必须还没有正文（有正文的章不能从大纲里删，避免丢版本）。"""
    action = "deliverable.outline"
    _check_writable(db, user, project, d, action)
    check_rev("大纲", d.revision, base_rev)   # A199：交付件 revision 每次写入加 1，旧页面不静默覆盖
    if any(not isinstance(t, str) for t in titles):   # 防止对象被 str() 成 Python 写法写进标题（测试 #34）
        raise DeliverableError(422, "sections 只能是章节标题字符串列表，例如 [\"现状梳理\", \"差距分析\"]")
    titles = [t.strip() for t in titles]
    if not titles or len(titles) > MAX_SECTIONS:
        raise DeliverableError(422, f"大纲要有 1～{MAX_SECTIONS} 章")
    if any(not t or len(t) > MAX_TITLE for t in titles):
        raise DeliverableError(422, f"章节标题不能为空，且不超过 {MAX_TITLE} 字")
    _guard(db, user, project, d, action, "\n".join(titles))
    _placeholders(db, user, project, d, action, "\n".join(titles))
    removed = [s for s in d.sections if s.seq > len(titles)]
    kept_content = [s.seq for s in removed if s.current_version]
    if kept_content:
        raise DeliverableError(409, f"第 {'、'.join(map(str, kept_content))} 章已有正文，不能从大纲里删去")
    now = utcnow()
    for s in removed:
        d.sections.remove(s)
    db.flush()
    for i, title in enumerate(titles, 1):
        s = get_section(d, i)
        if s is None:
            d.sections.append(DeliverableSection(seq=i, title=title, created_by=user.username, created_at=now,
                                                 updated_at=now))
        elif s.title != title:
            s.title, s.updated_at = title, now
    _touch(d, user)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, sections=len(titles), removed=len(removed), agent=agent_code or None)
    db.commit()
    db.refresh(d)
    return d


def write_section(db: Session, user: User, project: Project, d: Deliverable, seq: int, body: str, *,
                  note: str = "", agent_code: str = "", base_version: int | None = None,
                  structured: dict | None = None, inserted: list[str] | None = None) -> WriteResult:
    action = "deliverable.write"
    _check_writable(db, user, project, d, action)
    s = require_section(d, seq)
    body = (body or "").strip()
    note = (note or "").strip()
    if not body:
        raise DeliverableError(422, "正文不能为空")
    if len(body) > MAX_BODY_CHARS:
        raise DeliverableError(422, f"一章正文不超过 {MAX_BODY_CHARS} 字，请拆成多章")
    if len(note) > MAX_NOTE:
        raise DeliverableError(422, f"修改说明不超过 {MAX_NOTE} 字")
    _guard(db, user, project, d, action, f"{body}\n{note}", section=seq)
    _placeholders(db, user, project, d, action, f"{body}\n{note}", section=seq)
    current = get_version(s)
    if base_version is not None and base_version != s.current_version:
        raise SectionConflict(f"第 {seq} 章", s.current_version, base_version,
                              by=version_by(current) if current is not None else "",
                              at=current.created_at.isoformat() if current is not None and current.created_at else "",
                              fields=["正文"])
    sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
    if current is not None and current.body_sha == sha:
        raise DeliverableError(409, f"第 {seq} 章内容与当前版本 v{s.current_version} 相同，没有新建版本")
    sources = parse_sources(db, project, body)
    # 五期 B30：逐段来源（与上一版逐字相同的段落沿用来源；inserted 是写稿助手插入的内容，只比对不存）
    sources["blocks"] = provenance.build(db, body, agent_code=agent_code, previous=current, inserted=inserted)
    from . import kb_writable                      # 六期 #1586（总成 6.8 A3）：记写正文时本章的知识状态，变可写后提示重写（延迟导入免循环）
    kb_now = kb_writable.chapter_status(db, project, d.code, seq)
    if kb_now:
        sources["kb_status"] = kb_now
    if structured is not None:                     # 四期 A34：结构化真源随本版本存（见 app/project/structured.py）
        sources = {**sources, "structured": structured}
    gone = evidence_svc.withdrawn_codes(db, project)
    local = sorted({x["code"] for x in sources["evidence"]} & set(gone))
    if local:                                      # 仅现场使用（M4 ③）、已删除的证据不能引用
        reason = "local_only" if any(gone[c] == "已标为仅现场使用" for c in local) else "deleted"
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     deliverable=d.code, section=seq, reason=reason, evidence=local)
        listed = "、".join(f"{c}（{gone[c]}）" for c in local)
        raise DeliverableError(422, f"{listed} 不能在交付件里引用，请删去这些标注和据此写的内容")
    if agent_code:                                 # 三期 G2：记生成模型；顾问手改沿用上一版
        model, family = gateway.generation_model()
    else:
        model, family = (current.model, current.model_family) if current is not None else ("", "")
    v = SectionVersion(version=s.current_version + 1, body=body, char_count=len(body), body_sha=sha,
                       sources=sources, note=note, author=user.username, agent_code=agent_code,
                       model=model, model_family=family)
    s.versions.append(v)
    s.current_version, s.updated_at = v.version, utcnow()
    s.stale_reason, s.stale_at = "", None          # 四期 A31⑫：上游变更后重写即算复核过
    _touch(d, user)
    try:
        db.flush()
    except IntegrityError as e:                    # 两个人同时写同一章：后到的冲突
        db.rollback()
        raise DeliverableError(409, f"第 {seq} 章正在被同时修改，请刷新后重试") from e
    judgment.capture_edit(db, project, d, seq, current, v)
    from . import customizations                   # 四期 A30：编辑器一次性定制项随本章新版本用掉（延迟导入免循环）
    customizations.consume_one_time(db, project, d, seq)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, section=seq, version=v.version, length=len(body), body_sha=sha[:16],
                 sources=sources["counts"], unresolved=len(sources["unresolved"]), agent=agent_code or None)
    db.commit()
    db.refresh(v)
    return WriteResult(section=s, version=v)


# ---- 读取 ----

def totals(d: Deliverable) -> dict:
    """整份交付件当前版本的来源计数和核对不上的标注。"""
    out = {"evidence": 0, "knowledge": 0, "inferred": 0, "unresolved": 0}
    for s in d.sections:
        v = get_version(s)
        if v is None:
            continue
        for k in ("evidence", "knowledge", "inferred"):
            out[k] += (v.sources or {}).get("counts", {}).get(k, 0)
        out["unresolved"] += len((v.sources or {}).get("unresolved", []))
    return out


def outline(d: Deliverable) -> list[dict]:
    rows = []
    for s in d.sections:
        v = get_version(s)
        rows.append({"seq": s.seq, "title": s.title, "current_version": s.current_version,
                     "chars": v.char_count if v else 0, "updated_at": s.updated_at,
                     "sources": (v.sources or {}).get("counts", {}) if v else {},
                     "unresolved": (v.sources or {}).get("unresolved", []) if v else [],
                     "stale": s.stale_reason or "", "human_final": bool(v and not v.agent_code)})
    return rows


def diff(s: DeliverableSection, a: int, b: int) -> list[str]:
    va, vb = get_version(s, a), get_version(s, b)
    if va is None or vb is None:
        raise DeliverableError(404, "版本不存在")
    return list(difflib.unified_diff(va.body.splitlines(), vb.body.splitlines(), f"v{a}", f"v{b}", lineterm="", n=2))


def restore_section(db: Session, user: User, project: Project, d: Deliverable, seq: int, version: int,
                    base_version: int | None = None) -> WriteResult:
    """#1780“恢复到此版”= 用该版正文新建一版，不改历史；与当前相同 409；仍过可写校验、乐观锁与来源核对。"""
    s = require_section(d, seq)
    v = get_version(s, version)
    if v is None:
        raise DeliverableError(404, "版本不存在")
    return write_section(db, user, project, d, seq, v.body, note=f"恢复到 v{version}", base_version=base_version)


def read_for_agent(db: Session, project: Project, args: dict) -> dict:
    """工具 doc.generate 的 read：不带 deliverable 返回交付件清单；不带 section 返回大纲；
    带 section 返回该章当前版本正文（可分段）。"""
    if not str(args.get("deliverable", "")).strip():
        ds = db.scalars(select(Deliverable).where(Deliverable.project_id == project.id).order_by(Deliverable.code))
        return {"deliverables": [{"deliverable": d.code, "title": d.title, "status": d.status, "revision": d.revision,
                                  "sections": len(d.sections)} for d in ds]}
    d = require_deliverable(db, project, str(args.get("deliverable", "")))
    head = {"deliverable": d.code, "title": d.title, "status": d.status, "revision": d.revision}
    if args.get("section") in (None, ""):
        return {**head, "sections": [{k: r[k] for k in ("seq", "title", "current_version", "chars", "unresolved")}
                                     for r in outline(d)]}
    try:
        seq = int(args["section"])
        offset = max(0, int(args.get("offset", 0)))
        limit = max(1, min(int(args.get("limit", READ_CHARS)), READ_CHARS))
    except (TypeError, ValueError) as e:
        raise DeliverableError(422, "section、offset、limit 必须是整数") from e
    s = require_section(d, seq)
    v = get_version(s)
    if v is None:
        return {**head, "section": seq, "section_title": s.title, "version": 0, "body": "", "note": "该章还没有正文"}
    part = v.body[offset:offset + limit]
    return {**head, "section": seq, "section_title": s.title, "version": v.version, "body": part,
            "offset": offset, "total_chars": v.char_count, "has_more": offset + len(part) < v.char_count,
            "unresolved": (v.sources or {}).get("unresolved", [])}


def generate_for_agent(db: Session, user: User, project: Project, agent_code: str, args: dict) -> dict:
    """工具 doc.generate：action = read（默认）/ outline / write。"""
    action = str(args.get("action", "read"))
    if action == "read":
        return read_for_agent(db, project, args)
    d = require_deliverable(db, project, str(args.get("deliverable", "")))
    if action == "outline":
        sections = args.get("sections")
        if not isinstance(sections, list):
            raise DeliverableError(422, "outline 需要 sections：章节标题列表")
        d = set_outline(db, user, project, d, sections, agent_code=agent_code)
        return {"deliverable": d.code, "revision": d.revision,
                "sections": [{"seq": s.seq, "title": s.title, "current_version": s.current_version} for s in d.sections]}
    if action == "write":
        try:
            seq = int(args.get("section"))
            base = None if args.get("base_version") in (None, "") else int(args["base_version"])
        except (TypeError, ValueError) as e:
            raise DeliverableError(422, "section、base_version 必须是整数") from e
        r = write_section(db, user, project, d, seq, str(args.get("body", "")), note=str(args.get("note", "")),
                          agent_code=agent_code, base_version=base)
        return {"deliverable": d.code, "section": seq, "version": r.version.version, "revision": d.revision,
                "sources": r.version.sources["counts"], "unresolved": r.version.sources["unresolved"]}
    if action == "structured":
        return write_structured(db, user, project, d, args.get("data"), note=str(args.get("note", "")),
                                agent_code=agent_code)
    raise DeliverableError(422, "action 只能是 read、outline、write 或 structured")


def write_structured(db: Session, user: User, project: Project, d: Deliverable, data: object, *,
                     note: str = "", agent_code: str = "") -> dict:
    """四期 A34：结构化数据 → 校验 → 渲染成固定章节 → 逐章写入（内容没变的章跳过）。
    大纲须为空或以固定章节开头（不覆盖人写的其他章）。"""
    from . import structured as st                 # 延迟导入免循环

    if d.code.upper() == "D4":                     # 四期 A36：发现表以真源为准
        data = st.with_findings(db, project, data)
    elif d.code.upper() == "D6":                   # 五期 A80：差距清单以发现表为准
        data = st.with_gaps(db, project, data)
    elif d.code.upper() == "D7":                   # 五期 A68：D6 文件清单成措施行，清单以真源为准；A80 差距清单同上
        data = st.with_files(db, project, st.with_gaps(db, project, data))
    try:
        r = st.check(d.code, data)
    except st.StructuredError as e:
        raise DeliverableError(e.status, e.detail) from e
    if r.errors:
        raise DeliverableError(422, f"{d.code} 结构化数据校验未通过：" + "；".join(r.errors[:10]))
    secs = st.render(d.code, r.model)
    titles = [t for t, _ in secs]
    have = [s.title for s in d.sections]
    if have[:len(titles)] != titles:
        if any(s.current_version for s in d.sections):
            raise DeliverableError(409, f"{d.code} 已有非结构化章节，不能直接改成结构化输出，请先由顾问确认大纲")
        d = set_outline(db, user, project, d, titles, agent_code=agent_code)
    payload: dict | None = r.model.model_dump(mode="json")
    written: list[int] = []
    unresolved: list[str] = []
    for seq, (_, body) in enumerate(secs, 1):
        cur = get_version(require_section(d, seq))
        if cur is not None and cur.body_sha == hashlib.sha256(body.strip().encode("utf-8")).hexdigest():
            continue
        w = write_section(db, user, project, d, seq, body, note=note or "结构化输出", agent_code=agent_code,
                          structured=payload)
        payload = None                             # 整份真源只存在本次写的第一章版本上
        written.append(seq)
        unresolved += w.version.sources["unresolved"]
    return {"deliverable": d.code, "revision": d.revision, "written": written, "errors": [],
            "warnings": r.warnings, "unresolved": sorted(set(unresolved))}
