"""批量草稿初审（五期 A94，负责人 2026-12-04“1/2都做”，决策记录 2026-11-15“自动化优先”）。

批量导入的待审草稿先由机器按清单初审，人只看拿不准的；不另立审核规则，全部复用现有通道：

- 第二级（REF / MAP / MTD / CAS / OBJ / ENF / RAR / GLS / PIT，PIT 六期 #1848）：照旧交知识审核 Agent，全过自动发布、按比例抽检（B11）。
- 公开资料的 TPL / POL（公开 BMK 12-11 起、公开 PIT 12-20 起按第二级自动发布，#1240、#1848）：交同一个知识审核 Agent（kb-reviewer 0.4 已覆盖这几类），只出初审意见
  （agent_review.prereview / _advise），不自动发布；KB_PREREVIEW_AUTO_PUBLISH 打开才按第二级走（须负责人同意）。
- 依据原文 SRC（kb-source-split + kb-import --submit 进来的，没走 B10 原件哈希核验）：本模块按程序规则初审，不调模型：
  有文号或标准号（法律例外：原件不载主席令号，以通过日期 + 最新修正日期作版本标识、文号可空，负责人 2026-12-12，#1288）、合规关程序规则（机密级、来源白名单、资质用语、国标版权、写给 AI 的指令）、不与已发布条目重复或较旧。
  只出意见，不自动发布（原件不在、核不了哈希，放开须负责人同意）。
- 初审意见记成一条 review_role=agent 的审核记录（reviewer=platform:prereview），专家工作台据此标出要看的地方；
  未见问题的可在专家工作台“成批认可”（每批 ≤ 50 条，逐条走 review.review、各自留审计），有问题的留人逐条看。
- 第三级、公司做法、黄金样例、AI 基线、有防护标记或冻结的：规则要求人审，不在初审范围（只计数）。
- 合规审核：仍按四期 B43 自动为主，例外（来源不在白名单、去标识、投毒、抽检超标）按决策记录 2026-11-27 必须知识管理员，
  这里只标注不放行。
- 审计 kb.prereview 只记编号、版本、没过的规则键和结论，不记正文。
"""
from __future__ import annotations

import re
from collections import Counter

from sqlalchemy.orm import Session

from ..core import audit
from ..models import KbReview, KbVersion
from . import agent_review, compliance_auto, conflict_rules, meta
from . import review as rv

REVIEWER = agent_review.PREREVIEW_REVIEWER
ROLE = agent_review.ROLE           # 与 Agent 审核同一类记录：专家工作台、成批认可、校准都按它判断
RULES: dict[str, str] = {
    "ref_code": "没有文号或标准号",
    "confidential": "机密级检测命中",
    "source": "来源不在白名单",
    "boundary": "有资质结论用语",
    "copyright": "国标只收条款目录，不收全文",
    "poison": "疑似投毒：含写给 AI 的指令",
    "duplicate": "与已发布条目重复",
    "outdated": "比已发布的同一依据版本旧",
}
BUCKETS: dict[str, str] = {
    "agent_auto": "待交知识审核 Agent（全过自动发布、抽检）",
    "agent_prereview": "待交知识审核 Agent 初审（只出意见）",
    "src_rules": "待依据原文规则初审",
    "reviewed_ok": "初审未见问题（可成批认可）",
    "reviewed_flag": "初审有问题或拿不准（留人逐条看）",
    "human_required": "规则要求人审（第三级、公司做法、黄金样例、AI 基线、防护标记）",
    "other": "其他（自动审核关闭或类型不在范围）",
}


_LAW_NAME = re.compile(r"^中华人民共和国[^《》\s]{1,40}(法|法典)$")


def is_law(ref_document: str) -> bool:
    """依据文件是全国人大及其常委会通过的法律（《中华人民共和国××法》）；去书名号和末尾括注后判断。"""
    name = re.sub(r"[《》\s]", "", ref_document or "")
    name = re.sub(r"[（(][^）)]*[）)]$", "", name)
    return bool(_LAW_NAME.match(name))


def ref_code_ok(v: KbVersion) -> bool:
    """有文号或标准号；法律文号可空，但须有版本标识（通过日期 + 最新修正日期，写在 ref_version）；无文号公开资料标参考（B87）。"""
    if (v.ref_code or "").strip():
        return True
    if v.ref_status == "reference":          # 六期 B87：无文号公开资料（补全时已按 sources.codeless_ok 复核），标参考
        from .sources import codeless_kind

        return bool(codeless_kind(v.ref_document))
    return is_law(v.ref_document) and bool((v.ref_version or "").strip())


def _reviewed(v: KbVersion) -> KbReview | None:
    rows = [r for r in v.reviews if r.review_role == ROLE]
    return max(rows, key=lambda r: r.id or 0) if rows else None


def src_due(v: KbVersion, rerun: bool = False) -> bool:
    """rerun=True：已初审过的也重跑（补文号等依据字段后，#1295）。"""
    return (v.status == "in_review" and v.item.doc_type == "SRC" and v.source_type == "public"
            and v.deid_status == "not_needed" and not v.poison_flags and not v.item.frozen_by
            and (rerun or _reviewed(v) is None))


def src_failures(db: Session, v: KbVersion) -> list[str]:
    out = [] if ref_code_ok(v) else ["ref_code"]
    out += [k for k in compliance_auto.rule_exceptions(db, v) if k in RULES]
    verdict = conflict_rules.prejudge(db, v).verdict
    if verdict in ("duplicate", "outdated"):
        out.append(verdict)
    return out


def src_run(db: Session, v: KbVersion, rerun: bool = False) -> list[str] | None:
    """依据原文程序规则初审：返回没过的规则键（空表示未见问题）；不适用或已初审过（rerun=False）返回 None。"""
    if not src_due(v, rerun):
        return None
    failed = src_failures(db, v)
    issues = [RULES[k] for k in failed]
    comment = ("平台初审（依据原文，程序规则，只出意见）：" + ("未见问题" if not failed else "；".join(issues))
               + "。原件哈希未核验，由一位知识专家认可发布")
    decision, findings = "flag" if failed else "approve", {"level": "prereview", "rules_failed": failed, "issues": issues}
    old = next((r for r in v.reviews if r.reviewer == REVIEWER and r.review_role == ROLE), None)
    if old is not None:                    # 重跑（每版本一条初审记录，唯一约束）：就地更新
        old.decision, old.comment, old.findings = decision, comment[:1000], findings
    else:
        v.reviews.append(KbReview(reviewer=REVIEWER, review_role=ROLE, decision=decision, comment=comment[:1000],
                                  findings=findings))
    db.commit()
    audit.record(db, actor=REVIEWER, action="kb.prereview", result="allowed", doc_id=v.item.doc_id,
                 version=v.version, outcome="flag" if failed else "ok", rules_failed=failed)
    return failed


def bucket(v: KbVersion, auto_publish: bool) -> str:
    """待内容审核版本按初审去向分类（dry-run 计数用）。"""
    r = _reviewed(v)
    if r is not None:
        return "reviewed_ok" if r.decision == "approve" else "reviewed_flag"
    if rv.level3(v) or v.item.knowledge_kind in meta.EXPERT_ONLY_KINDS or v.poison_flags or v.item.frozen_by:
        return "human_required"
    if agent_review.prereview(v):
        return "agent_prereview"
    if agent_review.eligible(v):
        return "agent_auto" if auto_publish else "other"
    if src_due(v):
        return "src_rules"
    return "human_required" if v.source_type != "public" or v.deid_status != "not_needed" else "other"


def breakdown(db: Session, versions: list[KbVersion], auto_publish: bool) -> tuple[Counter, Counter]:
    """返回（初审去向计数, 合规例外键计数）。"""
    kinds: Counter = Counter()
    exc: Counter = Counter()
    for v in versions:
        kinds[bucket(v, auto_publish)] += 1
        for r in v.reviews:
            if r.review_role == compliance_auto.FLAG_ROLE and not compliance_auto.auto_passed(v):
                exc.update((r.findings or {}).get("exceptions", []))
    return kinds, exc
