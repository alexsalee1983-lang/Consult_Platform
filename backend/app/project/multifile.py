"""多文件交付件通用化（五期 A61，docs/交付链人机分工与页面.md 第六节 5、第七节 10、附录 SOC 制度基线、示意 20 v2）。

产品配置 outputs 里 per: document 的组件（SOC D6-C01 制度文件、IRE D6-C02 处置剧本、ISO D6-C01 程序文件……）
配了文件基线（products/<产品>.yaml 的 file_baselines，模块可追加）时，该交付件按“本次文件清单”逐份出：

1. 本次文件清单（build）：按基线与触发条件预填，一行一份（层级、文件名、新建 / 修订 / 保留、出不出及平台说明）。
   触发条件只看平台已有的东西：D5 方案正文与本次目标运营模型、合同要点卡范围、所选模块、发现平均目标分。
   默认“保留”的只进对照表、不起草。清单未开始起草前随 D5 等变化重算；开始起草后不再自动改。
2. 增减（change）：人只做增减，记结构类定制项（source=files），发“定制项审批”卡，项目经理确认后生效（on_card_resolved）；
   生效后加进清单 / 标为不出，已开始起草的追加该份并排起草。定制增加的文件没有公司母版。
3. 逐份起草（start → 每份一个后台任务 multifile.draft）：每份文件一次模型调用（agents/call.py → 网关），
   输入同交付链该步（本次目标运营模型、D3 等）加本份文件的要求与清单内其他文件名；平台按公文骨架编号（第一章 / 第一条，
   条号跨章连续），写成该交付件的一章（doc.generate，与交付链同一套写入规则）。人工改过的章（人工定稿）不覆盖。
   交付链走到写该交付件的一步时由 runs 交给这里，不再整份一次起草。
4. 全部起草完（_finish）：程序生成配套表单、新旧对照、差距映射三章；跨文件核对出卡（缺母版、条款重复、
   同一级别时限不一致、引用清单外的文件），卡最多 MAX_CARDS 张；卡处理后按选择重新起草相关文件。随后按自动推进规则排评审。
5. 导出全部（request_export → 后台任务 multifile.export）：每份文件一个 Word，三张表一个 Word，附清单.txt，打成 zip
   经 storage.py 存在项目区（项目代号/exports/ 下，删除项目时一并删除）；单件导出的冻结、对外硬规则、草稿水印照旧。
审计只记编号、份数、状态、大小和哈希，不记文件名以外的正文；文件名是基线配置或经机密级检测的定制名。
"""
from __future__ import annotations

import logging
import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import SessionLocal, utcnow
from ..core.permissions import membership
from ..models import AgentRun, Confirmation, Customization, Deliverable, DeliverableFile, Job, Project, User
from ..products import config as product_config
from ..services import gateway, guard, injection, jobs, storage
from . import configs, consistency, customizations, deliverables
from .node_names import file_label
from ..core.errors import ServiceError

logger = logging.getLogger(__name__)

JOB_DRAFT = "multifile.draft"
JOB_EXPORT = "multifile.export"
ACTIONS = ("新建", "修订", "保留")
SOURCE = "files"                      # 定制项入口（customizations.SOURCES）
FALLBACK_AGENT = "solution-policy-designer"
MISSING_MASTER = "缺母版"
CONFLICT = "跨文件冲突"
CARD_KINDS = (MISSING_MASTER, CONFLICT)
MAX_CARDS = 5                         # 跨文件核对一次最多出几张卡（A67 卡片上限前的临时口径）
MAX_ATTEMPTS = 3
MAX_TITLE = 60
DUP_MIN = 20                          # 两份文件逐字相同、不少于这么多字的条款算重复
INPUT_CHARS = 24000
TIER_RE = re.compile(r"(办法|规程|细则|说明书|制度|方针|规定|预案|剧本)$")
_ART = re.compile(r"^\s*(?:第[一二三四五六七八九十百零〇\d]+条|[-*•·]|\d+[.．、)）])\s*")
_LIMIT = re.compile(r"(特别重大|重大|较大|一般|一级|二级|三级|四级|紧急|高危)(告警|事件)[^。；;\n]{0,15}?"
                    r"(\d+)\s*(分钟|小时|个工作日|工作日|天)")
_CITE = re.compile(r"《([^》\n]{2,40}?)》")

FILE_RULES = (
    "本次只起草“本次文件清单”里的一份文件：《{title}》（层级：{tier}；处理：{action}{master}）。\n"
    "输出格式（平台据此编号排版，必须遵守）：用 Markdown，每一章以“## 章标题”开头，章标题不写“第几章”；"
    "每章下面一段写一条条款，不写“第几条”，平台统一编号（条号跨章连续）。条款要可执行（谁、何时、做什么、留什么记录）。\n"
    "全文最后可加两章：“## 配套表单”（每行一个表单名称）、“## 对应差距”（每行一条本文件落地的差距，用发现表里的说法）。\n"
    "本次清单里的其他文件：{others}。与它们分工，职责不重复写，需要时写“按《文件名》执行”；不要引用清单外的制度，"
    "客户现行制度只在证据里出现过的才能引用。\n"
    "只写客户代号，不写客户真实名称、人名、口令、IP 等机密级内容；不出具或暗示测评、认证结论。"
)


class FilesError(ServiceError, ValueError):
    pass


# ---- 基线（产品配置） ----

@dataclass(frozen=True)
class BaseFile:
    key: str
    tier: str
    title: str
    default: str
    when: Any
    skip: str = ""
    master: str = ""


@dataclass(frozen=True)
class Baseline:
    deliverable: str
    component: str
    version: str
    files: tuple[BaseFile, ...]
    forms: tuple[tuple[str, str], ...]          # (表单名, 所属文件 key)
    tables: dict[str, str] = field(default_factory=dict)   # forms / compare / gaps → 章节标题


def _file(raw: dict) -> BaseFile:
    d = str(raw.get("default") or "新建")
    if d not in ACTIONS:
        raise product_config.CatalogError(f"文件基线 {raw.get('key')} 的 default 只能是 {'/'.join(ACTIONS)}")
    if not raw.get("key") or not raw.get("title"):
        raise product_config.CatalogError("文件基线每份文件要有 key 和 title")
    return BaseFile(str(raw["key"]), str(raw.get("tier") or ""), str(raw["title"]), d, raw.get("when", "always"),
                    str(raw.get("skip") or ""), str(raw.get("master") or ""))


def _product(project: Project) -> product_config.Product | None:
    from ..agents.knowledge import product_code
    try:
        return product_config.product(product_code(project.service))
    except product_config.CatalogError:
        return None


def baseline(db: Session, project: Project, dcode: str) -> Baseline | None:
    """该交付件的文件基线：产品配置 outputs 里 per: document 的组件 + file_baselines；所选模块的同名组件基线追加。"""
    prod = _product(project)
    if prod is None:
        return None
    dcode = dcode.strip().upper()
    comps = (prod.raw.get("outputs") or {}).get(dcode) or []
    comp = next((c for c in comps if isinstance(c, dict) and c.get("per") == "document"), None)
    base = (prod.raw.get("file_baselines") or {}).get(comp["id"]) if comp else None
    if not isinstance(base, dict):
        return None
    files = [_file(f) for f in base.get("files") or [] if isinstance(f, dict)]
    forms = [(str(f["name"]), str(f.get("file") or "")) for f in base.get("forms") or [] if isinstance(f, dict)]
    try:
        mods = [m["code"] for m in configs.snapshot(db, project).get("modules") or []]
    except product_config.CatalogError:
        mods = []
    cat = product_config.catalog()
    for code in mods:
        extra = ((cat.modules[code].raw.get("file_baselines") or {}).get(comp["id"]) if code in cat.modules else None)
        if isinstance(extra, dict):
            files += [_file(f) for f in extra.get("files") or [] if isinstance(f, dict)]
            forms += [(str(f["name"]), str(f.get("file") or "")) for f in extra.get("forms") or [] if isinstance(f, dict)]
    names = {c.get("id"): c.get("name") for c in comps if isinstance(c, dict)}
    tables = {k: str(names.get(v) or v) for k, v in (base.get("tables") or {}).items() if k in ("forms", "compare", "gaps")}
    return Baseline(dcode, str(comp["id"]), str(base.get("version") or ""), tuple(files), tuple(forms), tables)


def applies(db: Session, project: Project, dcode: str) -> bool:
    return bool(dcode) and baseline(db, project, dcode) is not None


# ---- 触发条件 ----

@dataclass
class Context:
    d5: str = ""
    scope: str = ""
    modules: set[str] = field(default_factory=set)
    target: float | None = None


def context(db: Session, project: Project, extra_d5: str = "") -> Context:
    from . import findings, intake, runs
    # 五期 A78：只读已核对的卡（正式卡优先；A77 合并后改用 intake.prefill_card），取要点的 value
    card = intake.prefill_card(db, project)
    fields = (card.fields or {}) if card is not None else {}
    scope = " ".join(str((fields.get(k) or {}).get("value") or "") for k in ("scope", "deliverables", "goal"))
    try:
        mods = {m["code"] for m in configs.snapshot(db, project).get("modules") or []}
    except product_config.CatalogError:
        mods = set()
    scores = [f.target_score for f in findings.list_for_project(db, project) if f.target_score is not None]
    return Context(d5=f"{runs._deliverable_text(db, project, 'D5')}\n{extra_d5}", scope=scope, modules=mods,
                   target=sum(scores) / len(scores) if scores else None)


def hit(when: Any, ctx: Context) -> str:
    """命中返回平台说明（只含配置里的关键词），不命中返回空串。"""
    if when in (None, "always", True):
        return "必出"
    if not isinstance(when, dict):
        return ""
    for kw in when.get("d5") or []:
        if str(kw) and str(kw) in ctx.d5:
            return f"D5 方案含“{kw}”"
    for kw in when.get("scope") or []:
        if str(kw) and str(kw) in ctx.scope:
            return f"合同范围含“{kw}”"
    for m in when.get("modules") or []:
        if m in ctx.modules:
            return f"选了 {m} 模块"
    t = when.get("target_score")
    if t is not None and ctx.target is not None and ctx.target >= float(t):
        return f"发现平均目标分 ≥ {t}"
    return ""


# ---- 清单 ----

def rows(db: Session, project: Project, dcode: str) -> list[DeliverableFile]:
    return list(db.scalars(select(DeliverableFile).where(DeliverableFile.project_id == project.id,
                                                         DeliverableFile.deliverable_code == dcode.upper())
                           .order_by(DeliverableFile.position, DeliverableFile.id)))


MEASURE_SOURCE = "D6"                 # 五期 A68：D6 文件清单成 D7 措施行


def measure_files(db: Session, project: Project) -> list[DeliverableFile]:
    """五期 A68：D6 本次要起草的文件（纳入且不是“保留”），每份成 D7 的一条措施行。"""
    return [r for r in rows(db, project, MEASURE_SOURCE) if r.included and r.action != "保留"]


def measure_block(db: Session, project: Project) -> str:
    """D7 起草时交给模型的“D6 文件清单（措施行）”；D6 没有清单返回空串。"""
    fs = measure_files(db, project)
    if not fs:
        return ""
    lines = "\n".join(f"- [{MEASURE_SOURCE}:{r.file_key}] {r.action}《{r.title}》" for r in fs)
    return ("# D6 文件清单（措施行）\n\n下面每份制度文件在 D7 措施清单里各占一行（制定或修订并发布实施），"
            f"措施名写明文件名，行末标来源编号（如 [{MEASURE_SOURCE}:{fs[0].file_key}]）；其余措施照常排。\n\n{lines}")


def _started(rs: list[DeliverableFile]) -> bool:
    return any(r.status != "pending" for r in rs)


def preview(db: Session, project: Project, base: Baseline, ctx: Context) -> list[dict]:
    out = []
    for i, f in enumerate(base.files, 1):
        why = hit(f.when, ctx)
        keep = f.default == "保留"
        out.append({"file_key": f.key, "position": i, "tier": f.tier, "title": f.title, "action": f.default,
                    "included": bool(why) and not keep, "master": f.master,
                    "reason": (f.skip or "客户已有，只引用") if keep else (why or f.skip or "条件未命中")})
    return out


def build(db: Session, user: User, project: Project, dcode: str, extra_d5: str = "") -> list[DeliverableFile]:
    """建或刷新本次文件清单（可重复执行）。开始起草后不再按条件自动改，只补基线新增的文件。"""
    base = baseline(db, project, dcode)
    if base is None:
        raise FilesError(404, f"{dcode} 不是多文件交付件")
    have = {r.file_key: r for r in rows(db, project, dcode)}
    started = _started(list(have.values()))
    now = utcnow()
    for p in preview(db, project, base, context(db, project, extra_d5)):
        r = have.get(p["file_key"])
        if r is None:
            db.add(DeliverableFile(project_id=project.id, deliverable_code=base.deliverable, component_id=base.component,
                                   origin="baseline", status="pending", meta={}, created_at=now, updated_at=now, **p))
        elif not started and r.customization_id is None and r.status == "pending":
            r.included, r.reason, r.action, r.position, r.updated_at = (p["included"], p["reason"], p["action"],
                                                                         p["position"], now)
    db.flush()
    for item in _file_customizations(db, project, base.deliverable, ("active",)):
        _apply(db, project, base, item)
    audit.record(db, actor=user.username, action="deliverable.files_build", result="allowed", project_code=project.code,
                 deliverable=base.deliverable, baseline=base.version, files=len(base.files))
    db.commit()
    return rows(db, project, dcode)


def _file_customizations(db: Session, project: Project, dcode: str, status: tuple[str, ...]) -> list[Customization]:
    return list(db.scalars(select(Customization).where(
        Customization.project_id == project.id, Customization.source == SOURCE,
        Customization.deliverable_code == dcode, Customization.status.in_(status)).order_by(Customization.id)))


_ADD_TEXT = re.compile(r"增加《(.+?)》（(.*?)，(新建|修订)）")


def _apply(db: Session, project: Project, base: Baseline, item: Customization) -> DeliverableFile | None:
    """把已生效的文件增减定制项落到清单（可重复执行）。返回新纳入的文件。"""
    rs = rows(db, project, base.deliverable)
    r = next((x for x in rs if x.title == item.section_title), None)
    now = utcnow()
    if item.action == "remove":
        if r is not None and (r.included or r.customization_id != item.id):
            r.included, r.customization_id, r.updated_at = False, item.id, now
            r.reason = f"定制项 C-{item.id} 去掉（项目经理已确认）"
        return None
    if r is not None and r.included and r.customization_id == item.id:
        return None
    m = _ADD_TEXT.search(item.text or "")
    tier, action = (m.group(2), m.group(3)) if m else ("", "新建")
    if r is None:
        r = DeliverableFile(project_id=project.id, deliverable_code=base.deliverable, component_id=base.component,
                            file_key=f"X-{item.id}", position=max((x.position for x in rs), default=0) + 1,
                            tier=tier[:16], title=item.section_title[:100], action=action, origin="custom", master="",
                            status="pending", meta={}, created_at=now)
        db.add(r)
    elif r.action == "保留":
        r.action = action
    r.included, r.customization_id, r.updated_at = True, item.id, now
    r.reason = f"定制项 C-{item.id} 增加（项目经理已确认）"
    db.flush()
    return r


def change(db: Session, user: User, project: Project, dcode: str, add: list[dict], remove: list[int]) -> list[Customization]:
    """增减文件：每条记一条结构类定制项（source=files），发“定制项审批”卡，项目经理确认后生效。"""
    rs = build(db, user, project, dcode) if not rows(db, project, dcode) else rows(db, project, dcode)
    d = deliverables.require_deliverable(db, project, dcode)
    if d.status == "signed":
        raise FilesError(422, f"{d.code} 已签署，不能增减文件")
    if not add and not remove:
        raise FilesError(422, "请给出要增加或去掉的文件")
    by_id = {r.id: r for r in rs}
    titles = {r.title for r in rs if r.included}
    items: list[tuple[str, str, str]] = []           # (动作, 文件名, 定制项正文)
    for a in add:
        title = str(a.get("title") or "").strip().strip("《》")
        tier, action = str(a.get("tier") or "").strip(), str(a.get("action") or "新建")
        if not title or len(title) > MAX_TITLE or len(tier) > 16 or action not in ("新建", "修订"):
            raise FilesError(422, f"增加的文件要有文件名（不超过 {MAX_TITLE} 字），处理只能是新建或修订")
        if title in titles:
            raise FilesError(409, f"《{title}》已在本次文件清单里")
        items.append(("add", title, f"{d.code} 增加《{title}》（{tier}，{action}）"))
    for fid in remove:
        r = by_id.get(int(fid))
        if r is None or not r.included:
            raise FilesError(404, "要去掉的文件不在本次文件清单里")
        items.append(("remove", r.title, f"{d.code} 去掉《{r.title}》"))
    if guard.check("\n".join(t for _, _, t in items)).blocked:
        audit.record(db, actor=user.username, action="deliverable.files_change", result="blocked",
                     project_code=project.code, deliverable=d.code, items=len(items))
        db.commit()
        raise FilesError(422, "文件名命中机密级检测，未保存")
    out = []
    for act, title, text in items:
        item = Customization(project_id=project.id, source=SOURCE, kind="structure", action=act, section_title=title,
                             deliverable_code=d.code, text=text, status="pending_pm", created_by=user.username)
        db.add(item)
        db.flush()
        customizations._card(db, user, project, item, customizations.PM_KIND)
        customizations._record(db, user, project, "customization.create", item)
        out.append(item)
    db.commit()
    return out


def on_card_resolved(db: Session, user: User, c: Confirmation) -> None:
    """定制项审批卡（文件增减）生效后落到清单；缺母版、跨文件冲突卡按选择重新起草相关文件。
    在 customizations.on_card_resolved 之后调用。"""
    project = c.project
    if c.kind == customizations.PM_KIND:
        item = db.scalar(select(Customization).where(Customization.card_id == c.id))
        if item is None or item.source != SOURCE or item.status != "active":
            return
        base = baseline(db, project, item.deliverable_code)
        if base is None:
            return
        new = _apply(db, project, base, item)
        if base.deliverable == MEASURE_SOURCE:             # 五期 A68：D6 清单变了，D7 措施行受影响
            from . import freeze
            r = next((x for x in rows(db, project, base.deliverable) if x.title == item.section_title), None)
            freeze.on_files_changed(db, project, r.file_key if r is not None else f"X-{item.id}")
        db.commit()
        if new is not None and _started(rows(db, project, base.deliverable)):
            start(db, user, project, base.deliverable, only=[new.id])
        return
    if c.kind not in CARD_KINDS or not (c.subject or "").startswith(f"{c.deliverable_code}:"):
        return
    keys = _redraft_keys(c)
    if not keys:
        return
    rs = [r for r in rows(db, project, c.deliverable_code) if r.file_key in keys and r.included]
    if c.kind == MISSING_MASTER:
        for r in rs:
            r.action = "修订"
    db.commit()
    if rs:
        start(db, user, project, c.deliverable_code, only=[r.id for r in rs], force=True)


def _redraft_keys(c: Confirmation) -> set[str]:
    """卡的选择决定重新起草哪些文件：subject = 交付件:规则:相关文件……，选 A 才重起草（A 都是“改”）。"""
    parts = (c.subject or "").split(":")
    if c.choice != "A" or len(parts) < 3:
        return set()
    rule = parts[1]
    if rule == "master":
        return {parts[2]}
    if rule in ("dup", "ref"):
        return {parts[3]} if len(parts) > 3 else set()
    if rule == "num":
        return set(parts[3:])
    return set()


# ---- 起草 ----

def _step(db: Session, project: Project, dcode: str):
    from . import runs
    try:
        return next((s for s in runs.steps(db, project) if s.deliverable == dcode), None)
    except product_config.CatalogError:
        return None


def _sync_outline(db: Session, user: User, project: Project, d: Deliverable, agent: str, base: Baseline,
                  rs: list[DeliverableFile]) -> None:
    """大纲 = 纳入且要起草的文件 + 三张表。还没有正文时整份重排；有正文后只在末尾追加新文件，不挪动已有章。"""
    from ..agents import tools
    want = [r.title for r in rs if r.included and r.action != "保留"] + list(base.tables.values())
    have = [s.title for s in d.sections]
    if not any(s.current_version for s in d.sections):
        titles = want
    else:
        titles = have + [t for t in want if t not in have]
    if titles != have:
        tools.invoke(db, user, agent, "doc.generate", {"action": "outline", "deliverable": d.code, "sections": titles},
                     project.code)
        db.refresh(d)
    seq_of = {s.title: s.seq for s in d.sections}
    for r in rs:
        r.section_seq = seq_of.get(r.title) if r.included and r.action != "保留" else None
    db.commit()


def start(db: Session, user: User, project: Project, dcode: str, *, run: AgentRun | None = None,
          only: list[int] | None = None, force: bool = False, extra_d5: str = "") -> dict:
    """建清单、排大纲，给要起草的每份文件排一个后台任务（按份调用模型）。可重复执行：已起草的不重排（force 除外）。"""
    from . import runs
    dcode = dcode.strip().upper()
    d = deliverables.require_deliverable(db, project, dcode)
    if d.status == "signed":
        raise FilesError(422, f"{d.code} 已签署，不能重新起草")
    rs = build(db, user, project, dcode, extra_d5) if only is None else rows(db, project, dcode)
    base = baseline(db, project, dcode)
    step = _step(db, project, dcode)
    agent = step.agent if step else FALLBACK_AGENT
    _sync_outline(db, user, project, d, agent, base, rs)
    todo = [r for r in rs if r.included and r.action != "保留" and (only is None or r.id in only)
            and (force or r.status in ("pending", "failed"))]
    for r in todo:
        r.status, r.error, r.updated_at = "drafting", "", utcnow()
    db.commit()
    for r in todo:
        jobs.enqueue(db, JOB_DRAFT, {"file_id": r.id, "run_id": run.id if run else None, "actor": user.username},
                     created_by=user.username, project_code=project.code, max_attempts=runs.MAX_ATTEMPTS)
    audit.record(db, actor=user.username, action="deliverable.files_draft", result="allowed", project_code=project.code,
                 deliverable=dcode, files=len(todo), run_id=run.id if run else None)
    db.commit()
    if not todo:
        _finish(db, user, project, dcode)
    return {"deliverable": dcode, "files": len(todo), "listed": sum(1 for r in rs if r.included)}


class _Retry(Exception):
    pass


class _Failed(Exception):
    pass


def _inputs(db: Session, project: Project, run: AgentRun | None, step) -> str:
    from . import runs
    if run is not None and step is not None:
        try:
            return runs._step_inputs(db, project, run, step)[0]
        except runs.StepFailed as e:  # 步骤输入取不到时退回按当前版本拼输入，记一笔便于排查（A196 CQ-19，不记原文）
            logger.warning("多文件输入退回当前版本：%s", type(e).__name__)
    blocks = [f"# {c}（当前版本）\n\n{t}" for c in ("D5", "D3", "D4") if (t := runs._deliverable_text(db, project, c))]
    return "\n\n".join(blocks)[:INPUT_CHARS * 2]


def _confirmed(db: Session, project: Project, f: DeliverableFile) -> str:
    cards = db.scalars(select(Confirmation).where(Confirmation.project_id == project.id,
                                                  Confirmation.kind.in_(CARD_KINDS), Confirmation.status == "resolved",
                                                  Confirmation.deliverable_code == f.deliverable_code)
                       .order_by(Confirmation.id))
    lines = []
    for c in cards:
        if f.file_key in (c.subject or "").split(":"):
            chosen = next((o["text"] for o in c.options or [] if o.get("key") == c.choice), c.resolution or "")
            lines.append(f"- [{c.kind}] {c.title}：{chosen}")
    return ("# 顾问已确认事项（必须遵循）\n" + "\n".join(lines)) if lines else ""


def parse_file(text: str, title: str) -> tuple[list[tuple[str, list[str]]], list[str], list[str]]:
    """模型输出 → (章：[(章标题, [条款])], 配套表单, 对应差距)。去掉模型自己写的条号和项目符号。"""
    from . import runs
    sections, _ = runs.parse_output(text, title)
    chapters, forms, gaps = [], [], []
    for t, body in sections:
        t = re.sub(r"^第[一二三四五六七八九十百\d]+章\s*", "", t).strip() or title
        lines = [_ART.sub("", x).strip() for x in re.split(r"\n+", body or "")]
        lines = [x for x in lines if x and not x.startswith("|")]
        if t in ("配套表单", "表单"):
            forms += [x.strip("《》 ") for x in lines][:30]
        elif t in ("对应差距", "差距"):
            gaps += lines[:50]
        elif lines:
            chapters.append((t, lines))
    return chapters, forms, gaps


def render_file(chapters: list[tuple[str, list[str]]]) -> str:
    from .structured import chinese_numeral
    out, n = [], 0
    for ci, (t, arts) in enumerate(chapters, 1):
        out.append(f"**第{chinese_numeral(ci)}章 {t}**")
        for a in arts:
            n += 1
            out.append(f"第{chinese_numeral(n)}条 {a}")
    return "\n\n".join(out)


def _draft(db: Session, user: User, project: Project, f: DeliverableFile, run: AgentRun | None) -> None:
    from ..agents import call, knowledge, runtime, tools
    from . import runs
    step = _step(db, project, f.deliverable_code)
    agent = step.agent if step else FALLBACK_AGENT
    d = deliverables.require_deliverable(db, project, f.deliverable_code)
    s = deliverables.get_section(d, f.section_seq or 0)
    if s is None or s.title != f.title:
        raise _Failed("清单与大纲对不上")
    cur = deliverables.get_version(s)
    if cur is not None and not cur.agent_code:          # 人工定稿：刷新时跳过
        f.status = "manual"
        return
    try:
        doc = runtime.ready_doc(db, agent)
        card = runtime.project_card(db, user, agent, project.code)
        kb_block, _ = knowledge.retrieve(db, user, agent, project, f"{step.query if step else ''} {f.title}")
    except runtime.AgentNotReady as e:
        raise _Failed("Agent 暂不可用") from e
    except tools.ToolError as e:
        raise _Failed(f"工具调用被拒绝（{e.status}）") from e
    others = [r.title for r in rows(db, project, f.deliverable_code) if r.included and r.id != f.id]
    rules = FILE_RULES.format(title=f.title, tier=f.tier or "未定", action=f.action,
                              master=f"；按公司{f.master}母版结构" if f.master else "；没有公司母版，按通用公文结构",
                              others="、".join(f"《{t}》" for t in others) or "无")
    strict = runs.STRICT_RULES if project.tier == "strict" else ""
    message = "\n\n".join(x for x in (
        step.instruction if step else "", rules, strict, runs._resolved_cards(db, run) if run else "",
        _confirmed(db, project, f),
        customizations.prompt_block(db, project, f.deliverable_code),
        consistency.prompt_block(db, project, f.deliverable_code),   # 五期 A62 术语表与关键数字表
        injection.as_data("本次起草的输入材料", _inputs(db, project, run, step))) if x)
    try:
        c = call.call(db, agent, message, actor=user.username, doc=doc, project=project, level=doc.level,
                      system=runtime.system_prompt(doc, card, injection.as_data("检索到的知识库内容", kb_block))).completion
    except gateway.BlockedError as e:
        raise _Failed("输入命中机密级内容，未发往模型") from e
    except gateway.ExternalModelForbidden as e:
        raise _Failed("当前配置不允许把本项目发往外部模型") from e
    except gateway.GatewayError as e:
        raise _Retry("模型暂不可用") from e
    if c.demo:
        raise _Failed("未配置大模型")
    if (hit := guard.check(c.text)).blocked:                 # #693：报类别不报原文
        raise _Failed(f"模型输出命中机密级内容（{hit.labels()}），未保存")
    try:
        chapters, forms, gaps = parse_file(c.text, f.title)
    except runs.StepRetry as e:
        raise _Retry("模型输出格式不对") from e
    if not chapters:
        raise _Failed("模型输出没有条款")
    body = render_file(chapters)
    if cur is None or cur.body.strip() != body.strip():
        try:
            tools.invoke(db, user, agent, "doc.generate",
                         {"action": "write", "deliverable": d.code, "section": s.seq, "body": body,
                          "note": f"逐份起草：{f.title}"[:200]}, project.code)
        except tools.ToolError as e:
            raise _Failed(f"写入被拒绝（{e.status}）") from e
    f.meta = {**(f.meta or {}), "forms": forms, "gaps": gaps}   # 六期 A116：保留客户批注等
    f.status = "drafted"


@jobs.handler(JOB_DRAFT, model=True)
def _draft_job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        f = db.get(DeliverableFile, int(payload["file_id"]))
        if f is None or f.status != "drafting":
            return
        project = db.get(Project, f.project_id)
        user = db.scalar(select(User).where(User.username == str(payload.get("actor") or "")))
        run = db.get(AgentRun, int(payload["run_id"])) if payload.get("run_id") else None
        if project is None or project.deleted_at is not None:
            return
        try:
            if user is None or not user.is_active or membership(db, project.id, user.id) is None:
                raise _Failed("发起人已不是项目成员或账号已停用")
            _draft(db, user, project, f, run)
        except _Retry as e:
            db.rollback()
            if ctx.attempt < MAX_ATTEMPTS:
                raise jobs.JobError(str(e)) from e
            _mark_failed(db, f, str(e))
        except (_Failed, deliverables.DeliverableError) as e:
            db.rollback()
            _mark_failed(db, f, str(e) if isinstance(e, _Failed) else f"写入被拒绝（{e.status}）")
        f.updated_at = utcnow()
        audit.record(db, actor="worker", action="deliverable.file_draft", result="allowed", project_code=project.code,
                     deliverable=f.deliverable_code, file=f.file_key, status=f.status, reason=f.error or None)
        db.commit()
        if user is not None:
            _finish(db, user, project, f.deliverable_code)


def _mark_failed(db: Session, f: DeliverableFile, reason: str) -> None:
    db.refresh(f)
    f.status, f.error = "failed", reason[:200]


# ---- 全部起草完：三张表 + 跨文件核对 ----

def _table(head: list[str], body: list[list[str]]) -> str:
    from .structured import _table as t
    return t(head, body)


def tables(base: Baseline, rs: list[DeliverableFile]) -> dict[str, str]:
    on = [r for r in rs if r.included and r.action != "保留"]
    by_key = {r.file_key: r for r in on}
    forms: dict[str, str] = {}
    for name, key in base.forms:
        if key in by_key:
            forms.setdefault(name, by_key[key].title)
    for r in on:
        for name in (r.meta or {}).get("forms") or []:
            forms.setdefault(str(name)[:60], r.title)
    out = {}
    if "forms" in base.tables:
        out[base.tables["forms"]] = _table(["表单", "随哪份制度"], [[k, v] for k, v in forms.items()]) \
            if forms else "没有配套表单。"
    if "compare" in base.tables:
        listed = [r for r in rs if r.included or r.action == "保留"]
        out[base.tables["compare"]] = _table(["层级", "文件", "处理", "说明"],
                                             [[r.tier, r.title, r.action if r.included else "保留（引用）", r.reason]
                                              for r in listed]) if listed else "没有文件。"
    if "gaps" in base.tables:
        gaps: dict[str, list[str]] = {}
        for r in on:
            for g in (r.meta or {}).get("gaps") or []:
                gaps.setdefault(str(g)[:200], []).append(r.title)
        out[base.tables["gaps"]] = _table(["差距", "落在哪份制度"], [[g, "、".join(v)] for g, v in gaps.items()]) \
            if gaps else "没有制度与差距的映射。"
    return out


@dataclass
class Issue:
    kind: str
    subject: str
    title: str
    reason: str
    options: list[str]
    impact: str


def _articles(body: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"^第[一二三四五六七八九十百零]+条\s*(.+)$", body or "", re.M)]


def cross_check(dcode: str, rs: list[DeliverableFile], bodies: dict[str, str]) -> list[Issue]:
    """跨文件核对（程序规则，按优先级排）：缺母版 → 同一级别时限不一致 → 条款逐字重复 → 引用清单外的文件。"""
    on = [r for r in rs if r.included and r.action != "保留" and r.file_key in bodies]
    out: list[Issue] = []
    for r in on:
        if not r.master:
            out.append(Issue(MISSING_MASTER, f"{dcode}:master:{r.file_key}", f"《{r.title}》没有公司母版",
                             "这份不在文件基线里，没有公司母版，已按通用公文结构起草", ["改为修订客户现行制度并重新起草",
                                                                               "新建，我重点审这份"],
                             "选 A 这份改按修订处理并重新起草；选 B 保持新建"))
    limits: dict[str, dict[str, list[str]]] = {}
    for r in on:
        for m in _LIMIT.finditer(bodies[r.file_key]):
            limits.setdefault(m.group(1) + m.group(2), {}).setdefault(m.group(3) + m.group(4), []).append(r.file_key)
    titles = {r.file_key: r.title for r in on}
    for key, vals in limits.items():
        if len(vals) > 1:
            (v1, k1), (v2, k2) = list(vals.items())[:2]
            minority = sorted({*k2} - {*k1}) or sorted(k2)
            out.append(Issue(CONFLICT, f"{dcode}:num:{key}:" + ":".join(minority)[:40],
                             f"{key}的时限在各文件不一致",
                             f"《{titles[k1[0]]}》写 {v1}；《{titles[k2[0]]}》写 {v2}",
                             [f"统一为 {v1}，重新起草写 {v2} 的文件", "各自保留"], "选 A 写法不同的文件重新起草"))
    seen: dict[str, str] = {}
    pairs: dict[tuple[str, str], int] = {}
    for r in on:
        for a in set(_articles(bodies[r.file_key])):
            if len(a) < DUP_MIN:
                continue
            k = re.sub(r"\s+", "", a)
            if k in seen and seen[k] != r.file_key:
                pairs[(seen[k], r.file_key)] = pairs.get((seen[k], r.file_key), 0) + 1
            seen.setdefault(k, r.file_key)
    for (a, b), n in pairs.items():
        out.append(Issue(CONFLICT, f"{dcode}:dup:{a}:{b}", f"《{titles[a]}》和《{titles[b]}》职责或条款重复",
                         f"两份有 {n} 条逐字相同的条款", [f"只在《{titles[a]}》保留，《{titles[b]}》改为引用", "两份都保留"],
                         f"选 A《{titles[b]}》重新起草"))
    known = {r.title for r in rs}
    for r in on:
        for cited in sorted({m.group(1) for m in _CITE.finditer(bodies[r.file_key])}):
            if TIER_RE.search(cited) and cited not in known and not any(cited in t or t in cited for t in known):
                h = hashlib.sha256(cited.encode()).hexdigest()[:8]
                out.append(Issue(CONFLICT, f"{dcode}:ref:{r.file_key}:{h}", f"《{r.title}》引用了清单外的《{cited}》",
                                 "本次文件清单里没有这份；如是客户现行制度可保留引用",
                                 ["改为不引用，重新起草这份", "保留引用（客户现行制度）"], f"选 A《{r.title}》重新起草"))
    return out


def _finish(db: Session, user: User, project: Project, dcode: str) -> None:
    """所有要起草的文件都结束（起草完、人工定稿或失败）后：写三张表、跨文件核对出卡、按自动推进规则排评审。"""
    from ..agents import tools
    from . import autoflow, loops
    rs = rows(db, project, dcode)
    if any(r.status == "drafting" for r in rs) or not any(r.status in ("drafted", "manual") for r in rs):
        return
    base = baseline(db, project, dcode)
    d = deliverables.require_deliverable(db, project, dcode)
    if base is None or d.status == "signed":
        return
    step = _step(db, project, dcode)
    agent = step.agent if step else FALLBACK_AGENT
    seq_of = {s.title: s for s in d.sections}
    for title, body in tables(base, rs).items():
        s = seq_of.get(title)
        cur = deliverables.get_version(s) if s else None
        if s is None or (cur is not None and (cur.body.strip() == body.strip() or not cur.agent_code)):
            continue
        try:
            tools.invoke(db, user, agent, "doc.generate", {"action": "write", "deliverable": dcode, "section": s.seq,
                                                           "body": body, "note": "程序生成"}, project.code)
        except tools.ToolError:
            db.rollback()
    bodies = {}
    for r in rs:
        s = deliverables.get_section(d, r.section_seq or 0)
        if s is not None and (v := deliverables.get_version(s)) is not None:
            bodies[r.file_key] = v.body
    sent = 0
    for i in cross_check(dcode, rs, bodies)[:MAX_CARDS]:
        _, new = loops.platform_card(db, project, i.kind, i.subject, i.title, i.options, "A", i.reason, i.impact,
                                     user.username, deliverable=dcode, once=True)
        sent += int(new)
    audit.record(db, actor="worker", action="deliverable.files_check", result="allowed", project_code=project.code,
                 deliverable=dcode, files=len(bodies), cards=sent)
    db.commit()
    try:
        autoflow.scan_reviews(db, project)
    except Exception:  # noqa: BLE001  排评审出错不影响起草结果
        db.rollback()


# ---- 清单输出 ----

STATUS_NAMES = {"pending": "待起草", "drafting": "起草中", "drafted": "已起草", "manual": "人工定稿", "failed": "起草失败"}


def view(db: Session, project: Project, dcode: str) -> dict:
    """文件清单接口：已建的清单；还没建时给按当前条件的预览（不写库）。待项目经理确认的增减单列。"""
    base = baseline(db, project, dcode)
    if base is None:
        raise FilesError(404, f"{dcode} 不是多文件交付件")
    rs = rows(db, project, dcode)
    if rs:
        files = [{"id": r.id, "file_key": r.file_key, "tier": r.tier, "title": r.title, "action": r.action,
                  "included": r.included, "reason": r.reason, "custom": r.customization_id is not None,
                  "status": r.status if r.included and r.action != "保留" else "",
                  "status_name": STATUS_NAMES.get(r.status, "") if r.included and r.action != "保留" else "",
                  "section": r.section_seq} for r in rs]
    else:
        files = [{**p, "id": None, "custom": False, "status": "", "status_name": "", "section": None}
                 for p in preview(db, project, base, context(db, project))]
    pending = [{"id": i.id, "action": i.action, "title": i.section_title}
               for i in _file_customizations(db, project, base.deliverable, ("proposed", "pending_pm"))]
    on = [f for f in files if f["included"]]
    return {"deliverable": base.deliverable, "component": base.component, "baseline": base.version, "built": bool(rs),
            "count": len(on), "files": files, "pending": pending,
            "drafted": sum(1 for f in on if f["status"] in ("drafted", "manual")),
            "failed": sum(1 for f in on if f["status"] == "failed")}


# ---- 导出全部 ----

def _export_checks(db: Session, user: User, project: Project, d: Deliverable) -> None:
    from ..services import quality_incidents
    from . import outward
    frozen = quality_incidents.export_frozen(db, project.code, d.code)
    if frozen is not None:
        raise FilesError(409, f"{d.code} 因质量事件 #{frozen} 冻结导出，事件复盘关闭后恢复")
    text = "\n".join([d.title] + [f"{s.title}\n{v.body if (v := deliverables.get_version(s)) else ''}"
                                  for s in d.sections])
    if hits := outward.check(text):
        raise FilesError(422, f"{d.code} 正文命中对外硬规则（{'、'.join(hits)}），改正后再导出")


def request_export(db: Session, user: User, project: Project, dcode: str) -> int:
    d = deliverables.require_deliverable(db, project, dcode)
    if baseline(db, project, d.code) is None:
        raise FilesError(404, f"{d.code} 不是多文件交付件")
    if not storage.enabled():
        raise FilesError(503, "对象存储未启用，不能导出全部")
    if not any(r.section_seq and r.status in ("drafted", "manual") for r in rows(db, project, d.code)):
        raise FilesError(409, f"{d.code} 还没有起草好的文件")
    try:
        _export_checks(db, user, project, d)
    except FilesError:
        audit.record(db, actor=user.username, action="deliverable.export_all", result="blocked",
                     project_code=project.code, deliverable=d.code)
        db.commit()
        raise
    jid = jobs.enqueue(db, JOB_EXPORT, {"project_id": project.id, "deliverable": d.code, "actor": user.username},
                       created_by=user.username, project_code=project.code, max_attempts=3)
    audit.record(db, actor=user.username, action="deliverable.export_all", result="allowed", project_code=project.code,
                 deliverable=d.code, job_id=jid)
    db.commit()
    return jid


def export_key(project: Project, dcode: str, job_id: int) -> str:
    return f"{project.code}/exports/{dcode}-files-{job_id}.zip"


def build_zip(db: Session, user: User, project: Project, d: Deliverable) -> tuple[bytes, dict]:
    from . import export
    rs = [r for r in rows(db, project, d.code) if r.included and r.section_seq and r.status in ("drafted", "manual")]
    base = baseline(db, project, d.code)
    table_seqs = [s.seq for s in d.sections if base and s.title in base.tables.values() and s.current_version]
    buf, lines, n = io.BytesIO(), [f"{project.code} · {file_label(d.code, d.title)} · 导出全部", ""], 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, r in enumerate(rs, 1):
            x = export.export_deliverable(db, user, project, d, only=[r.section_seq], title=r.title)
            name = f"{i:02d} {r.tier} {r.title}{'-草稿' if x.draft else ''}.docx"
            z.writestr(name, x.data)
            lines.append(f"{name}（{r.action}）")
            n += 1
        if table_seqs:
            x = export.export_deliverable(db, user, project, d, only=table_seqs, title="配套表单与对照")
            z.writestr(f"{len(rs) + 1:02d} 配套表单与对照{'-草稿' if x.draft else ''}.docx", x.data)
            lines.append("配套表单与对照（" + "、".join(base.tables.values()) + "）")
        off = [r for r in rows(db, project, d.code) if not r.included]
        if off:
            lines += ["", "不出："] + [f"{r.tier} {r.title}：{r.reason}" for r in off]
        z.writestr("清单.txt", "\n".join(lines) + "\n")
    data = buf.getvalue()
    return data, {"files": n, "size": len(data), "file_sha": hashlib.sha256(data).hexdigest()[:16]}


@jobs.handler(JOB_EXPORT)
def _export_job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        project = db.get(Project, int(payload["project_id"]))
        user = db.scalar(select(User).where(User.username == str(payload.get("actor") or "")))
        if project is None or project.deleted_at is not None or user is None:
            return
        d = deliverables.require_deliverable(db, project, str(payload["deliverable"]))
        try:
            _export_checks(db, user, project, d)
        except FilesError as e:
            raise jobs.JobError(e.detail, retry=False) from e
        data, meta = build_zip(db, user, project, d)
        storage.put("project", export_key(project, d.code, ctx.job_id), data, "application/zip")
        audit.record(db, actor=user.username, action="deliverable.export_all", result="done", project_code=project.code,
                     deliverable=d.code, job_id=ctx.job_id, **meta)
        db.commit()


def export_job(db: Session, project: Project, dcode: str, job_id: int) -> Job:
    j = db.get(Job, job_id)
    if j is None or j.kind != JOB_EXPORT or j.project_code != project.code or f'"deliverable": "{dcode}"' not in j.payload:
        raise FilesError(404, "没有这次导出")
    return j


def delete_for_project(db: Session, project_id: int) -> int:
    from sqlalchemy import delete
    return db.execute(delete(DeliverableFile).where(DeliverableFile.project_id == project_id)).rowcount or 0
