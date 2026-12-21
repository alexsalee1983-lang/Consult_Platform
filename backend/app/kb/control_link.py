"""六期 #744：条目自动挂控制项（确定性一步，不调模型）。

试用机知识健康全红的根因是条目 control_ids 全空（只有条目文件或人工能写）。这里按条目正文里引到的条款
（`citations.find`：《文件》第 N 条、标准号 + 条款号、自己依据文件的标题条号）查控制项映射
（knowledge/controls/mappings_v0.yaml，与 B19 同一份），命中的控制项写进 control_ids：

- 只补空的：已有 control_ids（条目文件或人工写的）不动；
- 只认映射表里有的“文件 + 条款”，整篇引用不挂（太宽）；条目主产品不是 GEN 时只留本产品的控制项；
- 每日 worker 在存知识健康快照前跑一次（幂等），运维命令 kb-control-link 可手动补跑；
- 审计只记计数，不记原文。

引不到条款的条目经 Agent 按清单判断（第三步，`agent_backfill` / 任务 kb.control_link_agent）：
- 复用知识审核 Agent（agents/roles/kb-reviewer.md，不改 md），平台调用说明里给出本产品控制项清单（编号、名称、域），
  只经 agents/call.py → 网关；Agent 只能从清单里选，清单外编号丢弃；
- 置信达规则文件 label_confidence_min（0.8；“高”折 0.9）的直接写进 control_ids 并同步标签；都低于阈值的不写，记一条 review_role=control_link、decision=flag 的
  例外（findings 带候选编号，供知识管理员处理）；判为都不涉及的记 decision=approve、空候选；
- 每个现行版本只判一次（同一条记录即续跑标记，版本更新或 B64 换版标 stale 后重判）；演示模式、模型出错不记，下次再判；
- 分批：一个任务判 AGENT_BATCH 条，还有剩余就排下一个任务（同一时刻只排一个）；
  worker 每天在 KB_CONTROL_LINK_AGENT 打开时排；运维命令 kb-control-link --agent 手动排；
- 审计 kb.control_link_agent 只记编号、结果和计数，不记正文。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, contains_eager

from app.core.yamlx import yaml_load

from ..agents import call
from ..core import audit
from ..models import Job, KbItem, KbReview, KbVersion
from ..services import gateway, jobs
from . import citations, labels
from .conflict_rules import _CODE_YEAR, _PAREN
from .items import CONTROL_IDS_MAX

MAPPINGS_FILE = Path("knowledge") / "controls" / "mappings_v0.yaml"
CATALOG_FILE = Path("knowledge") / "controls" / "v0.yaml"
_OWN_SECTION = re.compile(r"\A\s*#{1,6}[^\n]*?(?<![\d./-])(\d{1,2}(?:\.\d{1,2}){0,4})[ \t]+\S")
_CODE_HEAD = re.compile(r"^((?:GB/T|GB/Z|GB|JR/T|GM/T|DL/T|YD/T|GA/T|GA)\s*\d+(?:\.\d+)?)")


def doc_key(name: str) -> str:
    """依据文件标识，与 conflict_rules.doc_keys 同一规则：标准号去年份，文件名去“中华人民共和国”和括号。"""
    name = name.strip()
    m = _CODE_HEAD.match(name)
    if m or citations._is_code(name):
        return "code:" + _CODE_YEAR.sub("", citations._norm_code(m.group(1) if m else name))
    return "doc:" + citations._norm_doc(_PAREN.sub("", name))


def _part(clause: str, code: bool) -> str:
    """映射表条款号转成 citations.find 的条号：标准条款 8.1.7.1 → 8-1-7-1，法规第 N 条写的是 N。"""
    return re.sub(r"[^a-z0-9]+", "-", clause.lower()) if code else clause.strip()


RULE = "r2"   # 挂法规则版本，改了 link_pool 指纹随之变，relink 给已挂的自动条目重算（#948 起 r2）


@lru_cache(maxsize=4)
def index(base: Path | None = None) -> dict[tuple[str, str], dict[str, int]]:
    """(文件标识, 条号) → {控制项编号: 映射强度}（同一控制项多行取最大强度）。"""
    from ..products.config import catalog_dir

    doc = yaml_load(((base or catalog_dir()) / MAPPINGS_FILE).read_text(encoding="utf-8")) or {}
    fws = {k: doc_key(str(v["name"])) for k, v in (doc.get("frameworks") or {}).items()}
    out: dict[tuple[str, str], dict[str, int]] = {}
    for code, rows in (doc.get("mappings") or {}).items():
        for r in rows or []:
            key = fws.get(r["fw"])
            if key:
                hit = out.setdefault((key, _part(str(r["clause"]), key.startswith("code:"))), {})
                c = str(code).upper()
                hit[c] = max(hit.get(c, 0), int(r.get("strength") or 0))
    return out


def _cap(found: dict[str, int]) -> list[str]:
    """超过 CONTROL_IDS_MAX 时按产品轮流取、产品内按强度从高到低（#948：不能按字母序截，否则 IRE 挤掉 SOC）。"""
    if len(found) <= CONTROL_IDS_MAX:
        return sorted(found)
    queues: dict[str, list[str]] = {}
    for c in sorted(found, key=lambda c: (-found[c], c)):
        queues.setdefault(c.split(".", 1)[0], []).append(c)
    picked: list[str] = []
    while len(picked) < CONTROL_IDS_MAX:
        for q in queues.values():
            if q and len(picked) < CONTROL_IDS_MAX:
                picked.append(q.pop(0))
    return sorted(picked)


def suggest(title: str, body: str, *, ref_document: str = "", ref_code: str = "", product: str = "GEN",
            base: Path | None = None) -> list[str]:
    """按引到的条款给出控制项编号（排序、至多 CONTROL_IDS_MAX 个，超了见 _cap）；引不到映射表里的条款返回空。"""
    idx = index(base)
    found: dict[str, int] = {}
    for text in (title, body):
        for doc, _, part in citations.find(text or "", ref_document, ref_code):
            for c, w in idx.get((doc_key(doc), part), {}).items():
                found[c] = max(found.get(c, 0), w)
    # #855：非国标文件按章节切（应急预案等），按正文首个标题的章节号挂，子节也挂上级章节（4.2.1 → 4.2、4）
    m = _OWN_SECTION.search(body or "")
    if m and ref_document and not citations._is_code(ref_code or ref_document):
        nums = m.group(1).split(".")
        for i in range(len(nums), 0, -1):
            for c, w in idx.get((doc_key(ref_document), ".".join(nums[:i])), {}).items():
                found[c] = max(found.get(c, 0), w)
    if product and product != "GEN":
        found = {c: w for c, w in found.items() if c.split(".", 1)[0] == product}
    return _cap(found)


def backfill(db: Session, *, base: Path | None = None, actor: str = "system") -> dict[str, int]:
    """给 control_ids 为空、有现行版本（或在候选影子期）的条目补挂控制项；返回 {"scanned", "linked"}。会提交。
    B83：待挂载池里满 60 天、已降为普通参考的不再自动挂。"""
    from . import link_pool

    old = link_pool.expired_versions(db)
    rows = db.execute(select(KbItem, KbVersion).join(KbVersion, KbVersion.id == KbItem.current_version_id)
                      .where(KbItem.retired.is_(False))).all()
    # #1172：候选影子期（B24①）还没有现行版本的条目按候选版本补挂（挂载是条目元数据，晋级后直接生效；
    # 交付侧检索仍只用已发布版本）
    rows += db.execute(select(KbItem, KbVersion).join(KbVersion, KbVersion.item_id == KbItem.id)
                       .where(KbItem.retired.is_(False), KbItem.current_version_id.is_(None),
                              KbVersion.status == "candidate")).all()
    scanned = linked = 0
    for item, v in rows:
        if item.control_ids or v.id in old:
            continue
        scanned += 1
        ids = suggest(v.title, v.body, ref_document=v.ref_document, ref_code=v.ref_code, product=item.product,
                      base=base)
        if ids:
            item.control_ids = ids
            labels.sync(db, item, source="auto")
            linked += 1
    if linked:
        audit.record(db, actor=actor, action="kb.control_link", result="allowed", scanned=scanned, linked=linked)
    db.commit()
    return {"scanned": scanned, "linked": linked}


# ---- 第三步：引不到条款的条目经 Agent 按清单判断 ----
AGENT = "kb-reviewer"
REVIEWER = f"agent:{AGENT}"
ROLE = "control_link"
KIND = "kb.control_link_agent"
LEVEL = "standard"
AGENT_BATCH = 50
MAX_BODY = 4000
CONFIDENCE = ("高", "中", "低")
CONF_SCORE = {"高": 0.9, "中": 0.6, "低": 0.3}   # K3（X12-6）：文字置信折成数值，与规则文件 label_confidence_min（0.8）比
STALE = "stale"          # B64：控制项目录或映射换版后作废的判断，按新清单重判（link_pool.relink）

OUTPUT_RULES = """

---

# 平台调用说明（本次只判断条目挂哪些公司控制项，不审核内容）

下面给出一条知识条目和本产品的控制项清单。请判断条目内容直接支撑哪些控制项（可用于该控制项的差距分析、整改建议），
只能从清单里选编号，最多 5 个；条目只是泛泛介绍、与清单都不直接相关时 links 为空。
置信度：高 = 条目明确讲到该控制项的要求或做法；中 = 部分相关；低 = 只是沾边。
**只输出一个 JSON 对象**，不要输出其他文字：

{"links": [{"id": "控制项编号", "confidence": "高 | 中 | 低"}], "reason": "一句话理由（不超过 60 字）"}"""


def confidence_score(x: object) -> float | None:
    """Agent 给的置信：0～1 的数（或数字字符串）原样用，高 / 中 / 低按 CONF_SCORE 折算；其余不认（None）。"""
    if isinstance(x, bool):
        return None
    if isinstance(x, int | float):
        v = float(x)
    else:
        t = str(x or "").strip()
        if t in CONF_SCORE:
            return CONF_SCORE[t]
        try:
            v = float(t)
        except ValueError:
            return None
    return v if 0 <= v <= 1 else None


@lru_cache(maxsize=4)
def _catalog(base: Path | None = None) -> tuple[tuple[str, str, str, str], ...]:
    """控制项清单：(编号, 产品, 域, 名称)。"""
    from ..products.config import catalog_dir

    doc = yaml_load(((base or catalog_dir()) / CATALOG_FILE).read_text(encoding="utf-8")) or {}
    return tuple((str(c["id"]).upper(), str(c.get("product", "")), str(c.get("domain", "")), str(c.get("name", "")))
                 for c in doc.get("controls") or [])


def candidates(product: str, base: Path | None = None) -> list[tuple[str, str, str]]:
    """本产品的控制项（GEN 给全部）：(编号, 域, 名称)。"""
    return [(c, d, n) for c, p, d, n in _catalog(base) if not product or product == "GEN" or p == product]


def _message(item: KbItem, v: KbVersion, cands: list[tuple[str, str, str]]) -> str:
    lines = "\n".join(f"- {c}｜{d}｜{n}" for c, d, n in cands)
    return (f"# 条目\n\n编号：{item.doc_id}\n标题：{v.title}\n\n{(v.body or '')[:MAX_BODY]}\n\n"
            f"# 控制项清单（编号｜域｜名称）\n\n{lines}")


def _record(db: Session, v: KbVersion) -> KbReview | None:
    return db.scalar(select(KbReview).where(KbReview.version_id == v.id, KbReview.reviewer == REVIEWER,
                                            KbReview.review_role == ROLE, KbReview.decision != STALE))


def _save_record(db: Session, v: KbVersion, decision: str, comment: str, findings: dict[str, Any]) -> None:
    stale = db.scalar(select(KbReview).where(KbReview.version_id == v.id, KbReview.reviewer == REVIEWER,
                                             KbReview.review_role == ROLE, KbReview.decision == STALE))
    if stale is not None:                       # B64 换版后重判：同一版本只有一条记录（唯一约束），原地改写
        stale.decision, stale.comment, stale.findings = decision, comment, findings
    else:
        db.add(KbReview(version_id=v.id, reviewer=REVIEWER, review_role=ROLE, decision=decision, comment=comment,
                        findings=findings))


def pending(db: Session, limit: int | None = None) -> list[tuple[KbItem, KbVersion]]:
    """control_ids 仍空、现行版本还没经 Agent 判过的条目（按编号顺序，续跑从这里接着来）。"""
    done = select(KbReview.version_id).where(KbReview.reviewer == REVIEWER, KbReview.review_role == ROLE,
                                             KbReview.decision != STALE)
    q = (select(KbItem, KbVersion).join(KbVersion, KbVersion.id == KbItem.current_version_id)
         .where(KbItem.retired.is_(False), KbVersion.id.not_in(done)).order_by(KbItem.id))
    out: list[tuple[KbItem, KbVersion]] = []
    for item, v in db.execute(q):
        if not item.control_ids:
            out.append((item, v))
            if limit is not None and len(out) >= limit:
                break
    return out


def judge(db: Session, item: KbItem, v: KbVersion, *, base: Path | None = None, actor: str = AGENT) -> str:
    """判一条：返回 linked（已挂）/ flagged（低置信进例外）/ none（都不涉及）/ skipped（没判，下次再判）。会提交。"""
    if item.control_ids or _record(db, v) is not None:
        return "skipped"
    cands = candidates(item.product, base)
    if not cands:
        return "skipped"
    allowed = {c for c, _, _ in cands}
    try:
        doc = call.load(db, AGENT)
        res = call.call(db, AGENT, _message(item, v, cands), actor=actor, doc=doc, extra=OUTPUT_RULES, level=LEVEL,
                        parse=call.json_object, role="review")
    except gateway.BlockedError as e:
        # #1876：条目内容被 guard 判机密级（不送模型）——不炸整批、不每批重试，记成例外交知识管理员（只记类别）
        labels_hit = e.result.labels()
        _save_record(db, v, "flag", f"控制项挂接 Agent：条目含机密级内容（{labels_hit}），未送判，请知识管理员处理",
                     {"linked": [], "candidates": [], "reason": "", "blocked": labels_hit})
        db.commit()
        audit.record(db, actor=actor, action="kb.control_link_agent", result="blocked", doc_id=item.doc_id,
                     version=v.version, categories=labels_hit, length=len(v.body or ""))
        return "flagged"
    except (call.AgentUnavailable, call.OutputInvalid, gateway.GatewayError) as e:
        audit.record(db, actor=actor, action="kb.control_link_agent", result="error", doc_id=item.doc_id,
                     error=type(e).__name__)
        db.commit()
        return "skipped"
    if res.completion.demo or not isinstance(res.data, dict):
        return "skipped"
    from .reconcile import load_rules

    floor = load_rules().label_confidence_min
    picks: dict[str, Any] = {}
    scores: dict[str, float] = {}
    for x in res.data.get("links") or []:
        if not isinstance(x, dict):
            continue
        code = str(x.get("id", "")).strip().upper()
        raw = x.get("confidence", "")
        score = confidence_score(raw)
        if code in allowed and score is not None and code not in picks:
            picks[code] = raw.strip() if isinstance(raw, str) else raw
            scores[code] = score
    high = sorted(c for c in picks if scores[c] >= floor)[:CONTROL_IDS_MAX]
    reason = str(res.data.get("reason", ""))[:200]
    if high:
        item.control_ids = high
        labels.sync(db, item, source="auto")
        outcome, decision = "linked", "approve"
        comment = f"控制项挂接 Agent：按清单判断挂 {len(high)} 个控制项"
    elif picks:
        outcome, decision = "flagged", "flag"
        comment = f"控制项挂接 Agent：候选置信都低于 {floor}，请知识管理员确认挂哪些控制项"
    else:
        outcome, decision = "none", "approve"
        comment = "控制项挂接 Agent：与本产品控制项都不直接相关"
    findings = {"linked": high, "candidates": [{"id": c, "confidence": f} for c, f in picks.items()],
                "reason": reason, "model": res.completion.model}
    _save_record(db, v, decision, comment, findings)
    db.commit()
    audit.record(db, actor=actor, action="kb.control_link_agent", result="allowed", doc_id=item.doc_id,
                 version=v.version, outcome=outcome, linked=len(high), candidates=len(picks),
                 model=res.completion.model, length=len(v.body or ""))
    return outcome


def exceptions(db: Session, limit: int = 200, body: bool = True) -> list[KbReview]:
    """低置信例外（decision=flag），条目仍没挂控制项的；知识管理员处理（改 control_ids 后自然出队）。
    #1403：body=False 不读版本正文（我的任务、挂点池计数等只用标题与编号的读路径）。"""
    # #902：原先逐条懒加载版本和条目（试用机两万条判断记录、每次 4 秒）；改为一次联表，只取当前版本、未下线的
    eager = contains_eager(KbReview.version)
    rows = db.scalars(select(KbReview).join(KbVersion, KbVersion.id == KbReview.version_id)
                      .join(KbItem, (KbItem.id == KbVersion.item_id) & (KbItem.current_version_id == KbVersion.id))
                      .where(KbReview.reviewer == REVIEWER, KbReview.review_role == ROLE,
                             KbReview.decision == "flag", KbItem.retired.is_(False))
                      .options(eager.contains_eager(KbVersion.item), *(() if body else (eager.defer(KbVersion.body),)))
                      .order_by(KbReview.id))
    out = []
    for r in rows:
        item = r.version.item
        if not item.control_ids:
            out.append(r)
            if len(out) >= limit:
                break
    return out


def agent_batch(db: Session, limit: int = AGENT_BATCH, *, base: Path | None = None) -> dict[str, int]:
    """判一批：返回各结果计数和 left（判完后还剩几条待判，至多 1 表示还有）。"""
    counts = {"linked": 0, "flagged": 0, "none": 0, "skipped": 0}
    for item, v in pending(db, limit):
        counts[judge(db, item, v, base=base)] += 1
    counts["left"] = len(pending(db, 1)) if counts["skipped"] < limit else 0
    return counts


def enqueue_agent(db: Session, created_by: str = "platform") -> int | None:
    """排一个分批任务；已有排队或在跑的、没有待判条目时不排。"""
    busy = db.scalar(select(Job.id).where(Job.kind == KIND, Job.status.in_(("queued", "running"))).limit(1))
    if busy is not None or not pending(db, 1):
        return None
    return jobs.enqueue(db, KIND, {}, created_by=created_by, max_attempts=3)


@jobs.handler(KIND, with_db=True)
def _job(db: Session, payload: dict, ctx: jobs.JobContext) -> None:
    r = agent_batch(db)
    if r["left"] and r["skipped"] == 0:
        jobs.enqueue(db, KIND, {}, created_by="platform", max_attempts=3)   # 续跑下一批
