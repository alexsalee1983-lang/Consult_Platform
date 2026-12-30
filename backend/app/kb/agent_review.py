"""知识审核 Agent 与自动发布（二期 B11，二期开发计划第十二节第二级，决策记录 2026-11-15“自动化优先”）。

- 适用：来源为公开资料、无需去标识的解读、映射、方法（REF / MAP / MTD），以及只含公开资料的案例、异议应答、常见坑
  （CAS / OBJ / PIT，PIT 六期 #1848），执法案例、参考架构、术语对照（ENF / RAR / GLS，决策记录 2026-11-16；ENF 须写依据文件）。提交审核（review.submit）后排后台任务 kb.agent_review，不在请求里调模型。
- 先过程序规则（RULES）：引用都已核对到依据原文（B8）、没有测评 / 认证结论用语、没有机密级内容、元数据和适用条件齐全；
  再把条目、引用到的依据原文和相近条目交给知识审核 Agent（agents/roles/kb-reviewer.md，经网关 gateway.complete），
  按审核清单 CHECKS 逐项判断。Agent 不授权任何工具，只返回 JSON 审查意见。
- 程序规则全过、Agent 七项都 pass、没有阻断 / 重要问题、结论“通过”：平台自动发布，版本 auto_review=agent，
  审核记录 reviewer=agent:kb-reviewer、review_role=agent；按 KB_SAMPLE_RATE_AGENT 随机抽检（最近抽检不通过率超过
  上限一半时比例加倍），抽检与 B10 共用队列（autopublish.sample_check）。
- 否则留在人工队列（两项人工审核照常），审核记录 decision=flag，findings 里是没过的规则、逐项检查和问题清单，
  审核页只看标出的问题。没接模型、模型出错、返回无法解析时同样转人工。
- 第三级（二期 B12）：项目沉淀、专家萃取、内部制度改造且去标识已通过的版本（review.level3），同样先过程序规则、
  再交 Agent 审，但只把意见记在审核页（decision approve = 未见问题 / flag = 有问题），不自动发布、不抽检，
  由一位知识专家（不能是作者）拍板；不受 KB_AGENT_AUTO_PUBLISH 影响。
- 暂停：KB_AGENT_AUTO_PUBLISH=false，或 Agent 自动发布的最近 20 次抽检不通过率超过 KB_SAMPLE_FAIL_MAX。
- 审计 kb.agent_review 只记编号、版本、没过的规则、Agent、提示词版本、模型、结论和计数，不记正文和意见。
- “不重复、不冲突”先过规则预判（四期试用缺陷，负责人 2026-11-25 同意，app/kb/conflict_rules.py）：真重复的第二级版本
  直接退回、不调模型；同一依据文件的不同条款、较新版本、原文，管辖地或行业不同的判不冲突；依据版本较旧的判不过转人工；
  其余相近条目连同依据文件、版本、行业和摘要交 Agent。规则判掉全部相近条目时这一项以规则为准。
- 积压重跑：python -m app.cli kb-agent-review-rerun，对规则预判上线前“不重复、不冲突”没过的待审版本各重跑一次（rerun）。
- 收录标准与判定（四期 B43，app/kb/intake_criteria.py）：Agent 同时按 6 条收录标准和按类型的固定问题给出四种判定之一，
  记在 findings.intake / findings.verdict；只有判定“收录”的才可能自动发布。KB_INTAKE_VERDICT_LIVE 开启后，“不收 /
  合并为印证 / 退回补充”由平台直接退回（status=rejected），关闭时只转人工。规则判真重复记“合并为印证”。
- 公开资料合规关（四期 B43，app/kb/compliance_auto.py）：第二级版本审完即按程序规则 + Agent 意见判合规，通过的平台记
  合规审核通过（内容存疑的只剩内容审核），例外才留给知识管理员。
"""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.config import get_settings
from ..core.db import utcnow
from ..models import KbItem, KbReview, KbVersion
from ..services import gateway, guard, jobs, model_catalog
from . import autopublish, candidate, citations, compliance_auto, conflict_rules, meta, precedence
from . import evidence_fill
from . import intake_criteria as ic
from . import review as rv

AGENT = "kb-reviewer"
REVIEWER = f"agent:{AGENT}"
ROLE = "agent"
KIND = "agent"                       # KbVersion.auto_review
LEVEL = "standard"
# 六期 #1240（负责人 12-11 #1228 Q4）：来源为公开资料的 BMK 不需要专家认可，按第二级自动发布、统计抽检；
# 基准数据的专家认可只限非公开来源（那时知识类型是公司做法，发布守卫 review.EXPERT_ONLY_KINDS 照旧拦）。
# 六期 #1848（总成 v3.5 6.0 第 3 条 D3，负责人 12-16）：常见坑 PIT 属实践层，与 OBJ 同口径按第二级自动发布、统计抽检，
# 不占专家工时；“视同公司做法要认可”旧口径作废。非公开来源的仍是公司做法，照旧由专家认可。
TYPES = ("REF", "MAP", "MTD", "CAS", "OBJ", "ENF", "RAR", "GLS", "BMK", "PIT")
# 五期 A94 批量草稿初审：kb-reviewer 0.4 已覆盖、但不在自动发布范围（决策记录 2026-11-15 ①）的公开资料类型，
# 只出初审意见、由知识专家认可（未见问题的可在专家工作台成批认可）；KB_PREREVIEW_AUTO_PUBLISH 打开才按第二级自动发布。
PREREVIEW_TYPES = ("TPL", "POL")
RULES = {"citations": "引用都已核对到依据原文", "boundary": "没有测评 / 认证结论用语",
         "confidential": "没有机密级内容", "metadata": "摘要、适用条件、依据文件齐全"}
CHECKS = {"faithful": "忠于原文", "no_addition": "不添加要求", "citation_fit": "引用对得上", "boundary": "资质边界",
          "confidential": "无客户与机密信息", "no_conflict": "不重复、不冲突", "applicability": "适用条件清楚"}
SEVERITIES = ("阻断", "重要", "建议")
MAX_BODY = 12_000
MAX_SOURCE = 2_000
MAX_SOURCES_TOTAL = 10_000

OUTPUT_RULES = """

---

# 平台调用说明

按上面的审核清单逐项判断，**只输出一个 JSON 对象**，不要输出其他文字：

{"checks": {"faithful": {"pass": true, "reason": "一句话理由"}, "no_addition": {...}, "citation_fit": {...},
            "boundary": {...}, "confidential": {...}, "no_conflict": {...}, "applicability": {...}},
 "issues": [{"severity": "阻断 | 重要 | 建议", "check": "对应的检查项键，如 citation_fit", "location": "位置", "problem": "问题", "suggestion": "修改建议"}],
 "conclusion": "通过 | 存疑"}

七项必须都给出；拿不准的 pass 写 false、理由以“存疑：”开头。
no_conflict 只对照“相近条目”一节逐条列出摘要的条目判断：与其中某条内容重复或要求矛盾才写 false，理由里写出对方的 KB 编号；
“已由规则判定”的条目不再判断；没有列出相近条目时写 true。
在同一个 JSON 对象里""" + ic.OUTPUT_FIELDS


@dataclass
class Outcome:
    status: str                              # published / manual / rejected（规则判真重复）/ skipped（不适用或已审过）
    rules_failed: list[str] = field(default_factory=list)
    agent: str = ""                          # ok / skipped / failed
    note: str = ""
    sampled: bool = False


def _public(v: KbVersion) -> bool:
    return (v.source_type == "public" and v.deid_status == "not_needed" and not v.poison_flags
            and not v.item.frozen_by)                             # 四期 B42 第③层：有防护标记的不交 Agent 自动发布


def src_eligible(v: KbVersion) -> bool:
    """#2506：公开依据原文 SRC 交知识审核 Agent（KB_SRC_AGENT_REVIEW）；来源白名单等程序规则在 run 里先核，没过的不调模型。"""
    return v.item.doc_type == "SRC" and get_settings().kb_src_agent_review and _public(v)


def eligible(v: KbVersion) -> bool:
    types = TYPES + (PREREVIEW_TYPES if get_settings().kb_prereview_auto_publish else ())
    return (v.item.doc_type in types and _public(v)) or src_eligible(v)


def prereview(v: KbVersion) -> bool:
    """五期 A94：公开资料的模板、制度母版（常见坑 #1848 起按第二级），Agent 只出初审意见（不自动发布、不抽检）。"""
    return (v.item.doc_type in PREREVIEW_TYPES and v.item.knowledge_kind not in meta.EXPERT_ONLY_KINDS
            and _public(v) and not eligible(v))


def advisory(v: KbVersion) -> bool:
    """第三级（二期 B12）：项目沉淀、专家经验、内部制度改造，Agent 只出意见，由一位知识专家拍板；五期 A94 初审同样只出意见。"""
    return rv.level3(v) or prereview(v)


PREREVIEW_REVIEWER = "platform:prereview"    # 依据原文平台初审（prereview.src_run）同记 review_role=agent，不算 Agent 审过
# #2506 在审准入分布（kb-agent-backfill --dry-run）：只有 agent 由 Agent 定去向，其余留人工卡并计数
ADMISSION = {"agent": "交知识审核 Agent（全过自动发布或进候选、抽检）",
             "level3": "须人担责：第三级（项目沉淀、专家经验、黄金样例），Agent 只出意见、一位知识专家拍板",
             "prereview": "Agent 初审只出意见（模板、制度母版；KB_PREREVIEW_AUTO_PUBLISH 关着，打开须负责人同意）",
             "protected": "须人担责：有防护标记或条目冻结", "private": "须人担责：非公开来源或去标识未确认",
             "off": "知识审核 Agent 不覆盖的类型或开关关着"}
# SRC 程序规则里须人担责的（决策记录 2026-11-27 合规例外必须知识管理员）：Agent 不判，留人工卡
SRC_HUMAN = ("source", "confidential", "poison", "boundary", "copyright")


def reviewed(v: KbVersion) -> bool:
    """有知识审核 Agent 的审核记录（平台初审 platform:prereview 不算）。
    #2506 A2：只出初审意见且未见问题（findings.level=prereview、approve）的，现已适用 Agent 定去向（如 KB_PREREVIEW_AUTO_PUBLISH
    后来打开）也不算，积压回扫重审一次，通过即进候选；否则会一直停在在审、等不来专家。"""
    elig = eligible(v)
    return any(r.review_role == ROLE and r.reviewer != PREREVIEW_REVIEWER
               and not (elig and r.decision == "approve" and (r.findings or {}).get("level") == "prereview")
               for r in v.reviews)


def admission(v: KbVersion) -> str:
    """在审版本的 Agent 准入类别（ADMISSION 的键）。"""
    if eligible(v):
        return "agent"
    if rv.level3(v):
        return "level3"
    if prereview(v):
        return "prereview"
    if v.poison_flags or v.item.frozen_by:
        return "protected"
    if v.source_type != "public" or v.deid_status != "not_needed":
        return "private"
    return "off"


def enqueue(db: Session, v: KbVersion, created_by: str) -> int | None:
    """提交审核后调用：适用的版本排队交知识审核 Agent。"""
    if not eligible(v) and not advisory(v):
        return None
    return jobs.enqueue(db, "kb.agent_review", {"version_id": v.id}, created_by=created_by, max_attempts=3)


def expert_input(v: KbVersion) -> bool:
    """专家输入（四期 B38①）：人工作者的版本，即第三级（项目沉淀、专家萃取、内部制度改造，含专家工作台答题生成的版本）。
    其余（公开资料由 Agent 起草）保持严格规则。"""
    return rv.level3(v)


# 专家输入时 Agent 的问题和检查项只有这三类保持“阻断”，其余降为建议
EXPERT_BLOCKING = ("citation_fit", "boundary", "confidential")


def tidy_format(text: str) -> str:
    """专家输入的程序化整理：空白、全半角、条款编号；不改语义。"""
    table = {**{0xFF10 + i: 0x30 + i for i in range(10)}, **{0xFF21 + i: 0x41 + i for i in range(26)},
             **{0xFF41 + i: 0x61 + i for i in range(26)}, 0x3000: 0x20, 0xFF0E: 0x2E}
    s = str(text or "").translate(table)
    s = re.sub(r"第\s*([0-9]+|[一二三四五六七八九十百千零〇两]+)\s*(条|款|章|节|项)", r"第\1\2", s)
    s = re.sub(r"(?<=[一-鿿]),[ ]*", "，", s)
    s = re.sub(r"(?<=[一-鿿]);[ ]*", "；", s)
    s = re.sub(r"(?<=[一-鿿]):(?!\d|//)[ ]*", "：", s)
    s = re.sub(r"(?<=[一-鿿])\?", "？", s)
    s = re.sub(r"(?<=[一-鿿])!", "！", s)
    s = "\n".join(line.rstrip().replace("\t", " ") for line in s.splitlines())
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def tidy_version(v: KbVersion) -> bool:
    """整理专家输入版本的标题、摘要、适用条件、正文；有改动返回 True（调用方提交事务）。"""
    changed = False
    for f in ("title", "summary", "applicability", "body"):
        old = getattr(v, f) or ""
        new = tidy_format(old)
        if new != old:
            setattr(v, f, new)
            changed = True
    return changed


def _metadata_missing(v: KbVersion) -> bool:
    return (not v.summary.strip() or not v.applicability.strip()
            or (v.item.doc_type in ("REF", "MAP", "ENF") and not v.ref_document.strip()))


def rule_advice(v: KbVersion, cites: list[citations.Citation]) -> list[str]:
    """专家输入时降为建议的程序规则（不阻断）：元数据缺项、引用尚未核对（库里没有对应依据原文）。"""
    out = []
    if any(not c.found and not c.doc_known for c in cites):
        out.append("citations")
    if _metadata_missing(v):
        out.append("metadata")
    return out


def rule_failures(db: Session, v: KbVersion) -> tuple[list[str], list[citations.Citation]]:
    cites = citations.for_version(db, v)
    text = f"{v.title}\n{v.summary}\n{v.applicability}\n{v.body}"
    failed = []
    expert = expert_input(v)
    # 专家输入只拦“引用与原文对不上”；尚未核对（库里没有该文件）给建议
    if any(not c.found and c.doc_known for c in cites) if expert else citations.pending(cites):
        failed.append("citations")
    from ..project.quality import qualification_hits

    if qualification_hits(text):
        failed.append("boundary")
    if guard.check(text).blocked:
        failed.append("confidential")
    if not expert and _metadata_missing(v):
        failed.append("metadata")
    return failed, cites


def _source_texts(db: Session, cites: list[citations.Citation]) -> list[str]:
    out, total, seen = [], 0, set()
    for c in cites:
        if not c.found or c.src_doc_id in seen:
            continue
        seen.add(c.src_doc_id)
        item = db.scalar(select(KbItem).where(KbItem.doc_id == c.src_doc_id))
        cur = db.get(KbVersion, item.current_version_id) if item is not None and item.current_version_id else None
        body = cur.body if cur is not None else ""
        if c.catalog:
            body = f"（条款目录，没有正文）{cur.title if cur is not None else ''}"
        piece = f"## {c.label()}（{c.src_doc_id}，{c.ref_status or '状态未知'}）\n{body[:MAX_SOURCE]}"
        if total + len(piece) > MAX_SOURCES_TOTAL:
            out.append(f"## 其余 {len(cites) - len(out)} 处引用的原文超出长度，未附")
            break
        out.append(piece)
        total += len(piece)
    return out


def _message(db: Session, v: KbVersion, cites: list[citations.Citation],
             pre: conflict_rules.Prejudge | None = None) -> str:
    item = v.item
    sim = conflict_rules.agent_block(pre if pre is not None else conflict_rules.prejudge(db, v))
    sources = "\n\n".join(_source_texts(db, cites)) or "（正文没有可核对的引用）"
    return (f"# 待审条目\n交付物类型：{item.doc_type}　行业：{'、'.join(item.industries or [])}　服务产品：{item.product}\n"
            f"标题：{v.title}\n摘要：{v.summary}\n适用条件：{v.applicability}\n"
            f"依据文件：{v.ref_document} {v.ref_version} {v.ref_code}\n来源：{v.source_detail}\n\n"
            f"## 正文\n{v.body[:MAX_BODY]}\n\n# 引用到的依据原文\n{sources}\n\n# 相近条目\n{sim}\n\n"
            f"{ic.prompt_block(item.doc_type, item.knowledge_kind)}")


def _clean(data: dict) -> tuple[dict, list[dict], str]:
    checks = {}
    raw = data.get("checks") if isinstance(data.get("checks"), dict) else {}
    for k in CHECKS:
        c = raw.get(k) if isinstance(raw.get(k), dict) else {}
        checks[k] = {"pass": c.get("pass") is True, "reason": str(c.get("reason") or "没有给出")[:300]}
    issues = []
    for x in (data.get("issues") or [])[:30]:
        if isinstance(x, dict) and str(x.get("problem", "")).strip():
            sev = x.get("severity") if x.get("severity") in SEVERITIES else "重要"
            issues.append({"severity": sev, "check": str(x.get("check", ""))[:30], "location": str(x.get("location", ""))[:100],
                           "problem": str(x["problem"])[:300], "suggestion": str(x.get("suggestion", ""))[:300]})
    conclusion = data.get("conclusion") if data.get("conclusion") in ("通过", "存疑") else "存疑"
    return checks, issues, conclusion


def _agent(db: Session, v: KbVersion, cites: list[citations.Citation],
           pre: conflict_rules.Prejudge | None = None, avoid: tuple[str, ...] = ()) -> tuple[str, str, dict, str, str]:
    """返回 (状态 ok/skipped/failed, 说明, findings, 提示词版本, 模型)。
    三期 G2：以 role="review" 调网关，排除条目起草模型的家族（G2③ 起记在版本上）；没记的网关按生成首选的家族排除；
    配置了模型目录时 findings 记 model_family 和 degraded（同家族降级）。"""
    try:
        doc = call.load(db, AGENT)
    except call.AgentUnavailable:
        return "skipped", "知识审核 Agent 未登记、已停用或 md 缺失", {}, "", ""
    try:
        r = call.call(db, AGENT, _message(db, v, cites, pre), actor=v.submitted_by or AGENT, doc=doc, extra=OUTPUT_RULES,
                      level=LEVEL, parse=call.json_object, role="review",
                      exclude_families=[f for f in (draft_family(v), *avoid) if f])
    except gateway.BlockedError:
        return "failed", "审查材料含机密级内容，未发送给模型", {}, doc.version, ""
    except gateway.GatewayError:
        return "failed", "模型调用失败", {}, doc.version, ""
    except call.OutputInvalid as e:
        return "failed", "Agent 返回格式无法解析", {}, doc.version, e.completion.model
    out = r.completion
    if out.demo:
        return "skipped", "未接入模型（演示模式）", {}, doc.version, out.model
    checks, issues, conclusion = _clean(r.data)
    findings = {"checks": checks, "issues": issues, "conclusion": conclusion,
                "intake": ic.clean(r.data, v.item.doc_type, v.item.knowledge_kind)}
    if out.family:
        findings |= {"model_family": out.family, "degraded": out.degraded}
    return "ok", "", findings, doc.version, out.model


def _side(status: str, findings: dict, model: str) -> dict:
    return {"status": status, "model": model, "family": findings.get("model_family", ""),
            "conclusion": findings.get("conclusion", ""), "passed": status == "ok" and agent_passed(findings)}


def family(recorded: str, model: str) -> str:
    """模型家族：网关记的（配置了模型目录时）优先，没有按模型 ID 认（model_catalog.family_of），都认不出返回空串。"""
    return recorded or model_catalog.family_of(model)


def draft_family(v: KbVersion) -> str:
    return family(v.model_family, v.model)


FAMILY_ISSUES = {"missing": "审核模型家族认不出，两家审核不算独立", "same": "第二审与第一审或起草模型同家族，两家审核不算独立"}
DEGRADED_NOTE = "按三期 G2 降级：照常自动发布、必抽检（缺第二家族，见健康检查 review_family）"


def _dual(db: Session, v: KbVersion, cites: list[citations.Citation], pre: conflict_rules.Prejudge,
          first: dict, first_model: str) -> dict:
    """六期 G3（#1239，总成第六节第 7 步）：第二家模型避开第一家的家族再审一遍，意见合并从严（任一家没过即没过、问题取并集）。
    一家通过、一家存疑 = 冲突，记 dual.conflict，内容审核卡归“裁决冲突”；第二家没给出结论的转人工。
    issue 2055（12-10 分层抽检口径）：第二审须与第一审、起草都不同家族；审核模型家族认不出（missing）或同家族（same）
    都不算独立（independent=false、family_issue），负责人 12-23 最终版：不转人工，按三期 G2 降级照常自动发布、必抽检，
    审计记 dual_independent=false；起草家族没记的另标 draft_family_missing。"""
    fam = family(first.get("model_family", ""), first_model)
    status, note, second, _pv, model = _agent(db, v, cites, pre, avoid=(fam,) if fam else ())
    a, b = _side("ok", first, first_model), _side(status, second, model)
    a["family"], b["family"] = fam, family(b["family"], model)
    draft = draft_family(v)
    issue = "missing" if not (fam and b["family"]) else "same" if b["family"] in (fam, draft) else ""
    dual = {"first": a, "second": b, "conflict": False, "checks_diff": [], "independent": not issue,
            "family_issue": issue, "draft_family": draft, "draft_family_missing": not draft}
    if status != "ok":
        return {**first, "conclusion": "存疑", "dual": dual,
                "dual_note": f"第二家模型未给出结论（{note}），转人工审核"}
    c1, c2 = first.get("checks", {}), second.get("checks", {})
    dual["checks_diff"] = [k for k in CHECKS if c1.get(k, {}).get("pass") != c2.get(k, {}).get("pass")]
    dual["conflict"] = a["passed"] != b["passed"]
    checks = {k: c2[k] if c1[k]["pass"] and not c2[k]["pass"] else c1[k] for k in CHECKS}   # _clean 保证七项齐全
    issues = first.get("issues", []) + [{**i, "by": "second"} for i in second.get("issues", [])]
    conclusion = "通过" if first.get("conclusion") == second.get("conclusion") == "通过" else "存疑"
    return {**first, "checks": checks, "issues": issues[:40], "conclusion": conclusion, "dual": dual,
            **({"dual_note": "两家模型结论冲突，已出裁决卡"} if dual["conflict"] else {})}


def _hetero(findings: dict) -> dict:
    """审计只多记家族和是否降级（只在配置了模型目录时有）。"""
    return {k: findings[k] for k in ("model_family", "degraded") if k in findings}


def relax_expert(findings: dict) -> dict:
    """专家输入：只有 citation_fit / boundary / confidential 保持阻断；其他问题的阻断与重要降为建议并记原级别，
    其他检查项没过也只记建议。"""
    issues = []
    for i in findings.get("issues", []):
        if i["severity"] in ("阻断", "重要") and i.get("check") not in EXPERT_BLOCKING:
            i = {**i, "severity": "建议", "original_severity": i["severity"]}
        issues.append(i)
    checks = {k: ({**c, "advisory": True} if not c.get("pass") and k not in EXPERT_BLOCKING else c)
              for k, c in findings.get("checks", {}).items()}
    return {**findings, "issues": issues, "checks": checks, "relaxed": True}


def expert_passed(findings: dict) -> bool:
    checks = findings.get("checks", {})
    return (len(checks) == len(CHECKS)
            and all(checks[k].get("pass") for k in EXPERT_BLOCKING)
            and not any(i["severity"] in ("阻断", "重要") for i in findings.get("issues", [])))


def agent_passed(findings: dict) -> bool:
    dual = findings.get("dual")
    if isinstance(dual, dict) and (dual.get("conflict") or dual.get("second", {}).get("status") != "ok"):
        return False                                    # G3：两家冲突或第二家没给结论，都不算通过
    if findings.get("relaxed"):
        return expert_passed(findings)
    return (findings.get("conclusion") == "通过"
            and all(c.get("pass") for c in findings.get("checks", {}).values())
            and len(findings.get("checks", {})) == len(CHECKS)
            and not any(i["severity"] in ("阻断", "重要") for i in findings.get("issues", [])))


def sample_rate(db: Session) -> float:
    s = autopublish.sample_stats(db, KIND)
    rate = get_settings().kb_sample_rate_agent
    if s["checked"] and s["failed"] / s["checked"] > s["fail_max"] / 2:
        rate *= 2
    from ..services import calibration
    return calibration.adjust(db, "review", min(1.0, rate))     # 五期 B32：按知识审核类的专家校准结论调


def family_issue(findings: dict) -> str:
    """两家审核不独立的原因键（FAMILY_ISSUES），独立或没走两家审核返回空串。"""
    d = findings.get("dual")
    return str(d.get("family_issue") or ("" if d.get("independent") else "missing")) if isinstance(d, dict) else ""


def retry_due(findings: dict | None) -> str:
    """#2242：Agent 审核记录值不值得重排——failed：模型不可用、出错或返回解析不了（Agent 没判成）；
    paused：程序规则全过、七项通过、判定收录，只因当时自动发布暂停转人工；其余（Agent 判存疑）空串，留人工。"""
    f = findings or {}
    if not f:
        return ""
    if f.get("agent") in ("failed", "skipped") and not f.get("duplicate_of"):
        return "failed"
    if (f.get("agent") == "ok" and not f.get("rules_failed") and agent_passed(f)
            and (f.get("verdict") or {}).get("verdict", "include") == "include"):
        return "paused"
    return ""


def run(db: Session, v: KbVersion, rerun: bool = False, refill: evidence_fill.Record | None = None,
        retry: bool = False) -> Outcome:
    """refill：issue 2055 补依据后重走（evidence_fill.attempt 已核过并写入），不再判“已审过”、不再补第二次。
    retry：#2242 在审去向重排（上一次 Agent 没判成或只因暂停转人工，见 retry_due），覆盖原记录重审。"""
    if v.status != "in_review" or not (eligible(v) or advisory(v)):
        return Outcome("skipped", note="不在待审状态或不适用")
    if (refill is None and reviewed(v) and not (rerun and conflict_rules.rerun_due(v))
            and not (retry and retry_due(conflict_rules.latest_agent_findings(v)))):
        return Outcome("skipped", note="已审过")
    tidied = False
    if expert_input(v):
        tidied = tidy_version(v)
        if tidied:
            db.commit()
    if v.item.doc_type == "SRC":
        return _src(db, v, rerun)
    failed, cites = rule_failures(db, v)
    pre = conflict_rules.prejudge(db, v)
    if pre.verdict == "duplicate" and not rv.level3(v):     # 初审（A94）同第二级：真重复直接退回
        return _duplicate(db, v, failed, pre, rerun)
    status, note, findings, prompt_version, model = _agent(db, v, cites, pre)
    if status == "ok" and get_settings().kb_dual_review:
        findings = _dual(db, v, cites, pre, findings, model)
        note = findings.pop("dual_note", "")
    findings = conflict_rules.apply({**findings, "rules_failed": failed, "agent": status, "note": note,
                                     "at": utcnow().isoformat(timespec="seconds")}, pre)   # #2362：区分 #2343 前的卡点
    if expert_input(v):
        findings = relax_expert(findings) | {"rules_advice": rule_advice(v, cites),
                                              "format_tidied": tidied}
        if tidied:
            findings["note"] = (findings["note"] + "；" if findings["note"] else "") + "已自动整理格式"
    live = get_settings().kb_intake_verdict_live
    decision = ic.decide(findings.get("intake", {}), v.item.doc_type, v.item.knowledge_kind, rules_failed=failed,
                         checks_passed=status == "ok" and agent_passed(findings), live=live)
    findings["verdict"] = decision.to_json()
    if advisory(v):
        return _advise(db, v, failed, status, findings, prompt_version, model, decision)
    if refill is None and status == "ok" and (need := evidence_fill.needs(v, findings, failed)):
        rec = evidence_fill.attempt(db, v, need)     # issue 2055：依据为空、用途 / 输入 / 步骤没答，先交 Agent 补
        if rec.ok:
            return run(db, v, rerun=rerun, refill=rec)
        findings["evidence_fill"] = rec.to_json()
        findings["note"] = (findings["note"] + "；" if findings["note"] else "") + rec.card()
    elif refill is not None:
        findings["evidence_fill"] = refill.to_json()
    if decision.verdict == "merge" and (pr := _merge_precedence(db, v, findings)):
        findings["precedence"] = pr                     # B69：本条按选优次序优于印证对象，不退回，转人工定主条目
    elif live and status == "ok" and decision.verdict != "include":
        if refill is not None:
            refill.stuck = ["review"]
            findings["evidence_fill"] = refill.to_json()
        return _verdict_return(db, v, failed, findings, decision, prompt_version, model, rerun)
    suspended = autopublish.suspended(db, KIND)
    fam_issue = family_issue(findings)
    passed = not failed and status == "ok" and agent_passed(findings) and decision.verdict == "include"
    ok = passed and not suspended
    if fam_issue:          # 负责人 12-23 最终版：不独立不转人工，降级照常发布、必抽检（下面 out.sampled）
        findings["degraded"] = True
        if passed and not suspended:
            findings["note"] = (findings["note"] + "；" if findings["note"] else "") + f"{FAMILY_ISSUES[fam_issue]}，{DEGRADED_NOTE}"
    if passed and suspended:
        findings["note"] = (f"{'Agent 已补全依据并复审通过' if refill is not None else 'Agent 审核通过'}，"
                            f"但自动发布已暂停（{suspended}），转人工审核")
    if refill is not None and not ok:
        refill.stuck = ["paused"] if passed else ["review"]
        findings["evidence_fill"] = refill.to_json()
        if refill.stuck != ["paused"]:
            findings["note"] = (findings["note"] + "；" if findings["note"] else "") + refill.card()
    summary = ("知识审核 Agent：七项检查通过，收录判定：收录" + (f"；{findings['note']}" if fam_issue else "") if ok else
               "知识审核 Agent：存疑，转人工审核"
               + (f"；程序规则未过：{'、'.join(RULES[k] for k in failed)}" if failed else "")
               + (f"；收录判定：{decision.label}（{'、'.join(decision.reasons[:4])}）"
                  if status == "ok" and decision.verdict != "include" else "")
               + (f"；{findings['note']}" if findings["note"] else ""))
    _save(db, v, decision="approve" if ok else "flag", comment=summary[:1000], findings=findings)
    compliance_auto.run(db, v, findings)        # 四期 B43：合规关自动为主，例外才留给知识管理员
    out = Outcome("published" if ok else "manual", rules_failed=failed, agent=status, note=note)
    if ok:
        v.auto_review = KIND
        # 同家族降级（G2）、两家审核不独立（issue 2055 family_issue）的独立性不足，一律进抽检
        out.sampled = bool(findings.get("degraded")) or secrets.SystemRandom().random() < sample_rate(db)
        if out.sampled:
            v.sample_state = "pending"
        db.commit()
        if candidate.enabled():      # 候选影子期（三期 B24①）：先当候选，达标后晋级
            candidate.stage(db, v, AGENT)
        else:
            rv.publish(db, v)
    else:
        db.commit()
    db.refresh(v)
    audit.record(db, actor=AGENT, action="kb.agent_review", result="allowed", doc_id=v.item.doc_id,
                 version=v.version, outcome=out.status, rules_failed=failed, agent=AGENT, agent_status=status,
                 prompt_version=prompt_version, model=model, issues=len(findings.get("issues", [])),
                 sampled=out.sampled, suspended=bool(suspended), rerun=rerun, prejudge=_counts(pre),
                 verdict=decision.verdict, **_hetero(findings), **_dual_audit(findings),
                 **({"evidence_fill": True} if refill is not None else {}))
    return out


def _src(db: Session, v: KbVersion, rerun: bool) -> Outcome:
    """#2506 依据原文 SRC：先跑依据原文程序规则（文号、合规关程序规则、重复或较旧），没过的不调模型、记存疑
    （须人担责的标 human_required）；全过交 Agent 七项检查，通过即按第二级落候选（依据层影子期）或发布、照常抽检。"""
    from . import prereview as pr

    failed = pr.src_failures(db, v)
    pre = conflict_rules.prejudge(db, v)
    if pre.verdict == "duplicate":
        return _duplicate(db, v, failed, pre, rerun)
    if failed:
        human = [k for k in failed if k in SRC_HUMAN]
        findings = {"rules_failed": failed, "agent": "skipped", "note": "依据原文程序规则未过，未交 Agent",
                    "human_required": human, "level": "src", "at": utcnow().isoformat(timespec="seconds")}
        _save(db, v, decision="flag", findings=findings,
              comment=("知识审核 Agent（依据原文程序规则）：存疑，" + ("须人担责，" if human else "")
                       + "转人工审核；程序规则未过：" + "、".join(pr.RULES[k] for k in failed))[:1000])
        compliance_auto.run(db, v, findings)
        db.commit()
        audit.record(db, actor=AGENT, action="kb.agent_review", result="allowed", doc_id=v.item.doc_id,
                     version=v.version, outcome="manual", rules_failed=failed, human_required=human, agent=AGENT,
                     agent_status="skipped", rerun=rerun, level="src")
        return Outcome("manual", rules_failed=failed, agent="skipped", note="程序规则未过")
    cites = citations.for_version(db, v)
    status, note, findings, prompt_version, model = _agent(db, v, cites, pre)
    if status == "ok" and get_settings().kb_dual_review:
        findings = _dual(db, v, cites, pre, findings, model)
        note = findings.pop("dual_note", "")
    findings = conflict_rules.apply({**findings, "rules_failed": [], "agent": status, "note": note, "level": "src",
                                     "at": utcnow().isoformat(timespec="seconds")}, pre)
    suspended = autopublish.suspended(db, KIND)
    passed = status == "ok" and agent_passed(findings)
    if family_issue(findings):
        findings["degraded"] = True
    ok = passed and not suspended
    if passed and suspended:
        findings["note"] = f"Agent 审核通过，但自动发布已暂停（{suspended}），转人工审核"
    summary = ("知识审核 Agent（依据原文）：程序规则与七项检查通过" if ok else
               "知识审核 Agent（依据原文）：存疑，转人工审核" + (f"；{findings['note']}" if findings["note"] else ""))
    _save(db, v, decision="approve" if ok else "flag", comment=summary[:1000], findings=findings)
    compliance_auto.run(db, v, findings)
    out = Outcome("published" if ok else "manual", agent=status, note=note)
    if ok:
        v.auto_review = KIND
        out.sampled = bool(findings.get("degraded")) or secrets.SystemRandom().random() < sample_rate(db)
        if out.sampled:
            v.sample_state = "pending"
        db.commit()
        if candidate.enabled():
            candidate.stage(db, v, AGENT)
        else:
            rv.publish(db, v)
    else:
        db.commit()
    db.refresh(v)
    audit.record(db, actor=AGENT, action="kb.agent_review", result="allowed", doc_id=v.item.doc_id,
                 version=v.version, outcome=out.status, rules_failed=[], agent=AGENT, agent_status=status,
                 prompt_version=prompt_version, model=model, issues=len(findings.get("issues", [])),
                 sampled=out.sampled, suspended=bool(suspended), rerun=rerun, prejudge=_counts(pre), level="src",
                 **_hetero(findings), **_dual_audit(findings))
    return out


def _dual_audit(findings: dict) -> dict:
    d = findings.get("dual")
    if not isinstance(d, dict):
        return {}
    return {"dual_conflict": d["conflict"], "second_model": d["second"]["model"], "second_status": d["second"]["status"],
            "dual_independent": bool(d.get("independent")), "family_issue": d.get("family_issue", ""),
            "draft_family_missing": bool(d.get("draft_family_missing"))}


def _merge_precedence(db: Session, v: KbVersion, findings: dict) -> dict | None:
    """“合并为印证”时，本条按统一选优次序（B69）严格优于对方已发布条目：返回 {primary, over, reason}，否则 None。"""
    other_id = findings.get("intake", {}).get("merge_with", "")
    other = conflict_rules._live(db, other_id) if other_id else None
    if other is None or other.item_id == v.item_id or not precedence.better(v, other):
        return None
    return {"primary": v.item.doc_id, "over": other_id, "reason": precedence.reason(v, other)}


def _verdict_return(db: Session, v: KbVersion, failed: list[str], findings: dict, decision: ic.Decision,
                    prompt_version: str, model: str, rerun: bool) -> Outcome:
    """KB_INTAKE_VERDICT_LIVE 开启：不收、合并为印证、退回补充由平台直接退回（同人工驳回，改了再建新版本提交）。"""
    merge_with = findings.get("intake", {}).get("merge_with", "")
    _save(db, v, decision="reject",
          comment=(f"知识审核 Agent：收录判定“{decision.label}”，平台退回（{'、'.join(decision.reasons[:6])}）"
                   + (f"；印证 {merge_with}" if decision.verdict == "merge" and merge_with else ""))[:1000],
          findings=findings)
    v.status = "rejected"
    db.commit()
    db.refresh(v)
    audit.record(db, actor=AGENT, action="kb.agent_review", result="allowed", doc_id=v.item.doc_id,
                 version=v.version, outcome="verdict_return", verdict=decision.verdict, rules_failed=failed,
                 agent=AGENT, agent_status="ok", prompt_version=prompt_version, model=model,
                 issues=len(findings.get("issues", [])), rerun=rerun, **_hetero(findings))
    return Outcome("rejected", rules_failed=failed, agent="ok", note=decision.label)


def _save(db: Session, v: KbVersion, decision: str, comment: str, findings: dict) -> None:
    """记 Agent 审核意见；积压重跑（rerun）时覆盖原来那条（每个版本一条 Agent 记录），原结论记在 findings.previous。"""
    old = next((r for r in v.reviews if r.review_role == ROLE and r.reviewer == REVIEWER), None)
    if old is None:
        v.reviews.append(KbReview(reviewer=REVIEWER, review_role=ROLE, decision=decision, comment=comment,
                                  findings=findings))       # 挂到关系上，同一会话里发布时读得到（会话提交后不过期）
        return
    findings = {**findings, "previous": {"decision": old.decision, "comment": (old.comment or "")[:300]}}
    old.decision, old.comment, old.findings, old.created_at = decision, comment, findings, utcnow()


def _counts(pre: conflict_rules.Prejudge) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in pre.relations:
        out[r.kind] = out.get(r.kind, 0) + 1
    return out


def _duplicate(db: Session, v: KbVersion, failed: list[str], pre: conflict_rules.Prejudge, rerun: bool) -> Outcome:
    """规则判真重复（正文规范化后与已发布条目相同）：本版本不发布，退回（同人工驳回），不调模型。"""
    ids = [r.doc_id for r in pre.of("duplicate")]
    findings = {"checks": {"no_conflict": pre.check()}, "issues": [], "conclusion": "存疑", "rules_failed": failed,
                "agent": "skipped", "note": "规则预判真重复，未交 Agent", "prejudge": pre.summary(), "duplicate_of": ids,
                "verdict": ic.Decision("merge", ["规则预判真重复"], False).to_json()}
    _save(db, v, decision="reject",
          comment=(f"知识审核 Agent（规则预判）：与已发布的 {'、'.join(ids)} 正文相同，真重复，"
                   "收录判定“合并为印证”，退回、不发布")[:1000],
          findings=findings)
    v.status = "rejected"
    db.commit()
    db.refresh(v)
    audit.record(db, actor=AGENT, action="kb.agent_review", result="allowed", doc_id=v.item.doc_id,
                 version=v.version, outcome="duplicate", duplicate_of=ids, rules_failed=failed, agent=AGENT,
                 agent_status="skipped", rerun=rerun, prejudge=_counts(pre))
    return Outcome("rejected", rules_failed=failed, agent="skipped", note="真重复")


def _advise(db: Session, v: KbVersion, failed: list[str], status: str, findings: dict, prompt_version: str,
            model: str, decision: ic.Decision | None = None) -> Outcome:
    """第三级：只把程序规则和 Agent 的意见记在审核页，不发布、不抽检；由一位知识专家（不能是作者）拍板。
    五期 A94 初审（公开资料）：同样只记意见，另要收录判定为“收录”才算未见问题；记完照第二级走合规自动关。"""
    level3 = rv.level3(v)
    clean = (not failed and status == "ok" and agent_passed(findings)
             and (level3 or decision is None or decision.verdict == "include"))
    findings["level"] = 3 if level3 else "prereview"
    head = "知识审核 Agent（第三级，只出意见）：" if level3 else "知识审核 Agent 初审（只出意见）："
    summary = (head + ("七项检查未见问题" if clean else "有问题或拿不准，见下方清单")
               + (f"；程序规则未过：{'、'.join(RULES[k] for k in failed)}" if failed else "")
               + (f"；收录判定：{decision.label}（{'、'.join(decision.reasons[:4])}）"
                  if not level3 and decision is not None and decision.verdict != "include" else "")
               + (f"；{findings['note']}" if findings["note"] else "") + "。由一位知识专家拍板发布")
    _save(db, v, decision="approve" if clean else "flag", comment=summary[:1000], findings=findings)
    if not level3:
        compliance_auto.run(db, v, findings)
    db.commit()
    db.refresh(v)
    audit.record(db, actor=AGENT, action="kb.agent_review", result="allowed", doc_id=v.item.doc_id,
                 version=v.version, outcome="advice", level=findings["level"], rules_failed=failed, agent=AGENT,
                 agent_status=status, prompt_version=prompt_version, model=model,
                 issues=len(findings.get("issues", [])), advice=len(findings.get("rules_advice", [])),
                 tidied=bool(findings.get("format_tidied")), prejudge=findings.get("prejudge", {}).get("verdict", ""),
                 **_hetero(findings))
    return Outcome("manual", rules_failed=failed, agent=status, note=findings.get("note", ""))


@jobs.handler("kb.agent_review", with_db=True, model=True)
def _job(db: Session, payload: dict, ctx: jobs.JobContext) -> None:
    v = db.get(KbVersion, int(payload["version_id"]))
    if v is not None:
        run(db, v, rerun=bool(payload.get("rerun")), retry=bool(payload.get("retry")))
