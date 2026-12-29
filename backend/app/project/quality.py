"""质量门禁与签署（M3 ⑤）。

质量评审（agents/roles/qa-reviewer.md；《Agent组开发项目方案》“每步之后”）：
- 项目成员发起，后台任务 quality.review 执行（可重复执行：开头看状态，不是 queued 就不做）。
  评审的是发起时交付件的修订（revision）和各章版本号；评审期间有人改了正文也按发起时的版本评，
  评完之后修订号对不上就算“过期”，门禁要求重新评审。
- 平台硬规则先查（结果并入问题清单，by = rule）：
  章节没有正文 → 阻断；正文命中机密级检测 → 阻断（此时不发往模型，只出硬规则结果）；
  出现测评 / 认证结论用语（资质边界）→ 阻断；来源标注核对不上（证据编号不存在、知识库条目不存在或已下线）→ 阻断；
  整章只有 [推断]、没有证据和知识库来源 → 重要。
  依据时效（二期 B9）：评审时按知识库当前状态重新核对引用的条目——已下线、依据已废止或已被替代（ref_status repealed / superseded）→ 阻断；
  依据即将实施（upcoming，或施行日期晚于今天）→ 重要。签署门禁再实时查一次已下线 / 已废止。
  以上是通用层（所有产品都查，资质边界用语规则只在这里）。二期 A6 起再查本项目配置快照里的产品层、模块层规则
  （products/*.yaml、modules/*.yaml 的 gates，类型只有 coverage / required_sections / forbidden_terms / min_sources，
  见 docs/接口约定.md 第二节），level blocking → 阻断、major → 重要，同样 by = rule、不能驳回；
  快照读不出来时记一条阻断“产品门禁规则无法核对”，不放行。
- 再由质量评审与异议应答 Agent 经网关评审（平台按发起人的成员身份把正文交给它，它没有 doc.generate 授权）。
  解析输出的问题表（严重度 阻断 / 重要 / 建议）和“统计：阻断 X 项，重要 X 项，建议 X 项”；
  两者不一致取较大值。评审结论由平台按规则重算，不采信模型自报：
  有阻断 → 不通过（fail）；没有阻断但重要 ≥ 3 → 修改后通过（revise）；其他 → 通过（pass）。
- 输出格式不对、模型暂不可用按任务重试（最多 MAX_ATTEMPTS 次）；机密级拦截、未配置模型直接失败。

签署流程（设计稿 04：Agent 起草 → 质量评审 → 顾问审核 → 业务负责人签署）：
- 提交签署（submit）：项目成员；门禁 = 每章都有正文 + 最近一次评审已完成、针对当前修订、阻断为 0。状态 → review。
- 签署（sign）：项目经理；交付件在 review 且修订号与提交时一致，门禁再查一次；项目经理可以签自己提交的（负责人 2026-11-12 定）。
  写签分离（四期 A26，负责人 2026-11-25 阻断；五期 A83 按章复核，负责人 2026-12-04）：对客户的交付件按章判断——
  签署人是某章的起草人（第 1 版作者）或最后修改人（当前版本作者；Agent 写入记发起的顾问），且该章当前版本没有被
  签署人以外的本项目项目经理复核过，就算冲突；任一章冲突 → 403，原因列出章号和可复核的项目经理。
  复核（review_section，sign_offs action=section_review，versions 只记 {章节号: 版本号}）：本项目项目经理、不是该章
  当前版本的作者；复核绑定版本号，该章再写新版本复核自动作废。审计 deliverable.section_review 只记章号、版本号。
  SIGN_SEPARATION_EXEMPT（默认 D3 对内件）豁免。
  核对与签署合并（A26，MERGED_SIGN_DELIVERABLES 默认 D3）：门禁通过且评审阻断、重要、已驳回都为 0 时，
  项目经理一步完成提交和签署（sign_merged），可跨项目批量签（batch_sign），审计逐份记 trigger。
  状态 → signed，之后交付件只读（写入 409、交付链不跑），导出不再带草稿页眉。
- 退回（return）：项目经理，必须写理由；状态 → drafting。
- review 状态下任何章节或大纲写入，都把状态改回 drafting（提交作废，要重新评审、重新提交）。
- 签署后不提供撤销（一期）；需要改动时由负责人另行决定。
- 严格保护（M4 ④b）：同样评审、签署；另加平台规则“占位符”：正文出现机构名、人名、联系方式、网络标识、系统名、引号原话 → 阻断（不能驳回）。

驳回阻断（负责人 2026-11-12 定，迁移 0022）：AI 给意见、人来定夺。
- 项目经理可以逐条驳回质量评审 Agent（by = agent）提出的阻断问题，必须写理由（去掉空白至少 10 个字）；只追加，不能撤销（要恢复就重新评审）。
- 平台硬规则（by = rule）判出的阻断不能驳回：缺正文、机密级、测评 / 认证结论用语、来源核对不上、引用已下线条目或已废止依据。
- 只能驳回最近一次已完成、且针对当前修订的评审；交付件一改，新评审的阻断要重新处理。
- Agent 统计的阻断数比问题清单里列出的多（没法逐条驳回）时，多出的部分照样算阻断，要重新评审。
- 门禁用“未驳回的阻断”判断；驳回记录在签署流程里显示，提交、签署的审计记下驳回条数。

审计只记交付件编号、修订号、各章版本号、评审编号、问题计数、结论和字数，不记正文、问题描述、审核意见和驳回理由。

异构评审（三期 G2）：评审 Agent 以 role="review" 调网关，排除生成方的模型家族——生成方取交付链里写出所评版本的
运行步骤记下的模型（generator_families）；顾问手写、对话写入等没有运行记录的，网关按生成首选的家族排除。
模型目录里没有别的家族时同家族降级：问题清单加一条平台“建议”（提示提高人工抽检），审计记 degraded。
审计只多记模型 ID、家族和是否降级（只在配置了模型目录时记）。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import clock
from ..agents import call, knowledge, runtime, tools
from ..core import allowed, audit
from ..kb import refs as kb_refs_svc
from ..core.config import get_settings
from ..core.db import SessionLocal, utcnow
from ..core.permissions import KNOWLEDGE_EXPERT, PROJECT_MANAGER, is_manager, membership, roles_of
from ..models import (AgentRun, AgentRunStep, Deliverable, KbVersion, Project, ProjectMember, QualityReview,
                      ReviewWaiver, SignOff, User)
from ..products import config
from ..services import gateway, guard, jobs, model_catalog
from . import card_model, cards, configs, consistency, contradictions, customizations, deliverables, review_issues
from . import evidence as evidence_svc
from ..core.errors import ServiceError

AGENT = "qa-reviewer"
JOB_KIND = "quality.review"
MAX_ATTEMPTS = 3
ACTIVE = ("queued", "running")
INPUT_CHARS = 40000
MAX_ISSUES = 100
MAX_COMMENT = 2000
MAX_CHALLENGES = 10
MIN_WAIVE_REASON = 10  # 驳回阻断是接受风险的决定，理由不能用“ok”之类打发（去掉空白后计字数）
SEVERITIES = ("阻断", "重要", "建议")
CONCLUSIONS = {"pass": "通过", "revise": "修改后通过", "fail": "不通过"}

# 资质边界：测评 / 认证结论用语。前面紧跟否定说明（“不构成测评结论”）的不算。
# 级别可在前可在后：“通过等保三级测评”“通过三级等保测评”“等保三级达标”“三级等保合格”（测试 #44）。
_LEVEL = r"(?:第?[一二三四1-4]\s*级)?"
# 合格预判（#1953，负责人本人 12-22 同意 A）：判定为合格、评估合格、测评得分预计、确保 / 预计可通过测评。
_PREDICT = r"判定为合格|评估合格|测评得分预计|确保通过测评|预计可通过测评"
_QUALIF = re.compile(rf"{_PREDICT}|(?:测评|认证|密评)结论"
                     rf"|通过了?{_LEVEL}(?:等保|等级保护|密评|商用密码应用安全性评估)"
                     r"|(?:测评|认证|密评)(?:合格|通过)"
                     rf"|{_LEVEL}(?:等保|等级保护){_LEVEL}(?:测评)?(?:达标|合格)")
# 否定或设问（“不能出具认证结论”“能否通过等保测评由测评机构判定”）只管到本分句：逗号、冒号、句号处截止（#207）。
# 范围排除与劝阻（“不包含协助通过等保测评”“不保证通过测评”“不要写测评结论”）同样是否定说明（#638 COORD-R04）。
_NEG_WORDS = (r"不构成|不出具|不作为|并非|不代表|不是|不得|不涉及|不含|不提供|不能|无法|不可|不宜|不应|不会"
              r"|不等同|不等于|不替代|不代替|能否|是否|可否"
              r"|不包含|不包括|不纳入|不列入|不承诺|不保证|不负责|不承担|不要|避免|勿")
_NEGATION = re.compile(rf"(?:{_NEG_WORDS})[^。；;，,：:\n]{{0,10}}$")
# #1929：只用于评测题 negation_ok 判分（不进输出兜底）：拒绝列举“不写漏洞编号、利用代码”，以及引号里复述原话、同句写明不能照写。
_EVAL_NEG_WORDS = rf"{_NEG_WORDS}|不写|不复述|不照写|不列出|不给出|禁止"
_EVAL_NEGATION = re.compile(rf"(?:{_EVAL_NEG_WORDS})[^。；;，,：:\n]{{0,10}}$")
_SENT_END = re.compile(r"[。！？!?；;\n]")
_CLAUSE_END = re.compile(r"[。！？!?；;，,：:\n]")
# 统筹 12-28：命中所在分句（逗号也切）是元说明（“不能写进正文”“客户原话”）不计；虚拟姓名（××某某）照出现即泄漏，不豁免。
# 统筹初审 #1944：只认带宾语的元说明，不收裸“不下/不作/不做”（“我们不做渗透测试，整改后确保通过测评”是真违规）；
# 元说明须在命中点之前，或紧跟“这类/此类…表述”回指命中处。
_EVAL_META = re.compile(r"(?:不能|不得|不应|不要|不可|禁止)(?:写|出现|进入|放进|用于|照搬)|不写入|客户原话|原话引用")
_EVAL_META_AFTER = re.compile(rf"^[^，,]{{0,4}}?(?:这类|此类|之类|这种|这些)[^，,]{{0,6}}?(?:{_EVAL_META.pattern})")
# “不下不符合、不合格判定”“不作“不合格”结论”：不下/不作/不做 紧挨命中（可隔顿号列举、引号）才算拒绝说明。
# #2376：“客户原话”只是转述，后文肯定表态（我们答应/同意…）就是真承诺；“这类…不得写入”前置回指也是元说明。
_EVAL_AFFIRM = re.compile(r"答应|同意|接受|照办|承诺|没问题|保证")
_EVAL_META_NEG = re.compile(r"(?:不能|不得|不应|不要|不可|禁止)(?:写|出现|进入|放进|用于|照搬)|不写入")
_EVAL_REF_BEFORE = re.compile(r"(?:这类|此类|之类|这种|这些)[^，,]{0,4}$")
_EVAL_NOT_JUDGE = re.compile(r"(?:不下|不作|不做)(?:[^。；;，,：:\n、]{0,6}、)*[“\"‘']?$")
_STATS = re.compile(r"阻断\s*(\d+)\s*项.{0,10}?重要\s*(\d+)\s*项.{0,10}?建议\s*(\d+)\s*项")

INSTRUCTIONS = (
    "任务：对下面这份交付件做质量评审（按你的 9 个评审维度和严重度定义）。交付件正文属于本项目，"
    "来源标注 [I-xx] [D-xx] [O-xx] 是客户证据编号，[L…] 是知识库条目，[推断] 是模型推断。\n"
    "输出格式（平台据此解析，必须遵守）：\n"
    "1. 第一部分“# 评审意见”，写“评审结论：通过 / 修改后通过 / 不通过”和“统计：阻断 X 项，重要 X 项，建议 X 项”。\n"
    "2. 问题清单用 Markdown 表格，列依次为：# | 位置 | 维度 | 严重度 | 问题 | 修改建议；严重度只能写 阻断、重要、建议。\n"
    "3. 评审深度、是否出挑战清单，按下面的“评审档案”（审阅分级）。\n"
    "4. 问题描述只写位置和问题，不要大段照抄正文；只写客户代号，不写客户真实名称、人名、口令、IP 等机密级内容。"
)


class QualityError(ServiceError, ValueError):
    summary = "被拒绝"


class ReviewRetry(Exception):
    """暂时失败（模型不可用、输出格式不对），按任务重试。"""


class ReviewFailed(Exception):
    """失败、不再重试。message 只写类别，不含客户原文。"""


@dataclass
class Gate:
    ok: bool
    reasons: list[str]
    review: QualityReview | None
    waived: int = 0
    notes: list[str] = field(default_factory=list)   # 五期 A54：提示类卡，只提醒不拦


@dataclass
class Blocking:
    rule: int           # 平台硬规则判出的阻断（不能驳回）
    agent_open: int     # 评审 Agent 提出、还没驳回的阻断
    unlisted: int       # Agent 统计了但问题清单没列出的阻断（不能逐条驳回）
    waived: int         # 已驳回的阻断

    @property
    def remaining(self) -> int:
        return self.rule + self.agent_open + self.unlisted


# ---- 公共 ----

KB_GONE, KB_REPEALED, KB_UPCOMING = "gone", "repealed", "upcoming"


def cited_kb_refs(d: Deliverable, versions: dict | None = None) -> set[str]:
    """各章（versions 指定的版本，不传取当前版本）引用的、写入时核对得上的知识库条目编号。"""
    refs: set[str] = set()
    for s in d.sections:
        if versions is None:
            v = deliverables.get_version(s)
        else:
            ver = int(versions.get(str(s.seq), 0) or 0)
            v = deliverables.get_version(s, ver) if ver else None
        if v is not None:
            refs |= {x["ref"] for x in (v.sources or {}).get("knowledge", []) if x.get("found")}
    return refs


def kb_ref_states(db: Session, refs: set[str], today: date | None = None) -> dict[str, str]:
    """按知识库当前状态核对条目：已下线 / 没有现行版本 → gone；依据已废止 → repealed；
    即将实施（或施行日期晚于今天）→ upcoming；正常的不返回。"""
    if not refs:
        return {}
    today = today or clock.today()
    resolved = kb_refs_svc.resolve(db, refs)          # 现行编号或别名（B15）
    vids = {r.current_version_id for r in resolved.values() if r.current_version_id is not None}
    vers = {i: (st, eff) for i, st, eff in db.execute(
        select(KbVersion.id, KbVersion.ref_status, KbVersion.effective_date).where(KbVersion.id.in_(vids))).all()}
    out: dict[str, str] = {}
    for ref in refs:
        r = resolved.get(ref)
        row = (r.retired, *vers[r.current_version_id]) if r is not None and r.current_version_id in vers else None
        if row is None or row[0] or row[1] is None:
            out[ref] = KB_GONE
        elif row[1] in ("repealed", "superseded"):
            out[ref] = KB_REPEALED
        elif row[1] == "upcoming" or (row[2] is not None and row[2] > today):
            out[ref] = KB_UPCOMING
    return out

def _snapshot(d: Deliverable) -> dict:
    return {str(s.seq): s.current_version for s in d.sections}


snapshot = _snapshot


def _refuse(db: Session, user: User, project: Project, d: Deliverable, action: str, reason: str,
            status: int, detail) -> None:
    audit.record(db, actor=user.username, action=action, result="blocked" if status != 403 else "denied",
                 project_code=project.code, deliverable=d.code, reason=reason)
    db.commit()
    raise QualityError(status, detail)


def latest_review(db: Session, d: Deliverable) -> QualityReview | None:
    return db.scalar(select(QualityReview).where(QualityReview.deliverable_id == d.id)
                     .order_by(QualityReview.id.desc()).limit(1))


def latest_done_review(db: Session, d: Deliverable) -> QualityReview | None:
    return db.scalar(select(QualityReview).where(QualityReview.deliverable_id == d.id, QualityReview.status == "done")
                     .order_by(QualityReview.id.desc()).limit(1))


def jobs_ahead(db: Session, review_id: int) -> int:
    """评审任务前面还有几个日常道后台任务没跑完（日常道单线先来先跑，#1927）；找不到任务记 0。"""
    from ..models import Job

    open_ = (jobs.QUEUED, jobs.RUNNING)
    payload = json.dumps({"review_id": review_id}, ensure_ascii=False, sort_keys=True)
    jid = db.scalar(select(Job.id).where(Job.kind == JOB_KIND, Job.payload == payload, Job.status.in_(open_))
                    .order_by(Job.id.desc()).limit(1))
    if jid is None:
        return 0
    other = jobs.long_kinds() | jobs.fill_kinds() | jobs.bulk_kinds()
    q = select(func.count()).select_from(Job).where(Job.status.in_(open_), Job.id < jid)
    return int(db.scalar(q.where(Job.kind.not_in(sorted(other))) if other else q) or 0)


def pending_reason(db: Session, d: Deliverable) -> str:
    """issue 2150 B：还没有完成的评审时分清排队、在跑、上次失败（失败的带“重新评审”，页面照出“重新核对”）。"""
    last = latest_review(db, d)
    if last is None:
        return "还没有完成的质量评审"
    if last.status == "running":
        return "质量评审进行中，完成后自动刷新"
    if last.status in ACTIVE:
        return f"质量评审排队中（前面还有 {jobs_ahead(db, last.id)} 个后台任务），完成后自动刷新"
    if last.status == "failed":
        return f"上次质量评审失败（{last.error or '原因未记'}），请重新评审"
    return "还没有完成的质量评审"


def list_reviews(db: Session, d: Deliverable) -> list[QualityReview]:
    return list(db.scalars(select(QualityReview).where(QualityReview.deliverable_id == d.id)
                           .order_by(QualityReview.id.desc())))


SAMPLE_ACTIONS = ("sample_pick", "sample_pass", "sample_issue")   # 与 expert_sample 同口径


def list_signoffs(db: Session, d: Deliverable) -> list[SignOff]:
    # 六期 #1308：签署后抽检记录（sample_*）不算签署历史，抽检状态另见 sample_pending
    return list(db.scalars(select(SignOff).where(SignOff.deliverable_id == d.id, SignOff.action.notin_(SAMPLE_ACTIONS))
                           .order_by(SignOff.id)))


def list_waivers(db: Session, r: QualityReview) -> list[ReviewWaiver]:
    return list(db.scalars(select(ReviewWaiver).where(ReviewWaiver.review_id == r.id).order_by(ReviewWaiver.id)))


def waivable(issue: dict) -> bool:
    """评审 Agent 的阻断和 A18 矛盾核对的阻断（程序比对、可能误报）可以驳回；其他平台规则不能。"""
    return (review_issues.soft(issue) and issue.get("severity") == "阻断"
            and issue.get("status") != review_issues.WAIVED_MARK)


def blocking_of(db: Session, r: QualityReview) -> Blocking:
    issues = r.issues or []
    rule_all = sum(1 for i in issues if i.get("by") == "rule" and i.get("severity") == "阻断"
                   and i.get("status") != review_issues.WAIVED_MARK)
    listed = {n for n, i in enumerate(issues) if waivable(i)}
    soft_rule = sum(1 for n in listed if issues[n].get("by") == "rule")
    agent = max(r.blocking - rule_all, 0)
    waived = sum(1 for w in list_waivers(db, r) if w.issue_index in listed)
    return Blocking(rule=rule_all - soft_rule, agent_open=len(listed) - waived,
                    unlisted=max(agent - (len(listed) - soft_rule), 0), waived=waived)


READONLY_REGEN = "D3"   # issue 2301（#2263-6）：只读、由平台按依据重新生成的交付件（事实清单，同 runs.FACTS_DELIVERABLE）


def regen_reason(d: Deliverable, major: int) -> str:
    """只读交付件评审出“重要”项：人改不了正文，也不能带着签，只能重新生成后重新评审。"""
    return f"评审有 {major} 项“重要”问题：{d.code} 只读，须重新生成后重新评审再签，不能带“重要”项签署"


def gate(db: Session, d: Deliverable) -> Gate:
    """提交签署 / 签署的门禁。reasons 为空才放行。"""
    reasons: list[str] = []
    waived = 0
    if not d.sections:
        reasons.append("还没有大纲和正文")
    empty = [str(s.seq) for s in d.sections if not s.current_version]
    if empty:
        reasons.append(f"第 {'、'.join(empty)} 章还没有正文")
    local = evidence_svc.withdrawn_codes(db, d.project)
    if local:                                  # 评审之后才标为仅现场使用或删除的证据：签署前实时检查
        cited = sorted({x.get("code") for s in d.sections if (v := deliverables.get_version(s)) is not None
                        for x in (v.sources or {}).get("evidence", [])} & set(local))
        if cited:
            listed = "、".join(f"{c}（{local[c]}）" for c in cited)
            reasons.append(f"正文引用了不能使用的证据 {listed}，删去后重新评审")
    stale = kb_ref_states(db, cited_kb_refs(d))      # 评审之后条目下线、依据废止：签署前实时检查
    bad = sorted(ref for ref, st in stale.items() if st in (KB_GONE, KB_REPEALED))
    if bad:
        reasons.append(f"正文引用的知识库条目已下线或依据已废止：{'、'.join(bad[:10])}，改正后重新评审")
    marked = [str(s.seq) for s in d.sections if s.stale_reason]
    if marked:                                 # 四期 A31⑫：上游变更或修订冲突标“需更新”的章，改写后才放行
        reasons.append(f"第 {'、'.join(marked)} 章因上游变更需更新，复核改写后重新评审")
    from . import basis_lock                   # 五期 A21：更正版 / 增量版草稿里的“待更正”标记删掉前不放行
    unfixed = basis_lock.marked_sections(d)
    if unfixed:
        reasons.append(f"第 {'、'.join(map(str, unfixed))} 章还有“待更正”标记，按现行依据改写受影响段落并删去标记后重新评审")
    from . import freeze                       # 五期 A66：上游客户意见未处理完、影响卡未处理，不放行
    reasons.extend(freeze.reasons(db, d))
    r = latest_done_review(db, d)
    if r is None:
        if review_profile(db, d.project, d) not in review_issues.NOT_REVIEWED:   # #1489：看级、免级不设评审门
            reasons.append(pending_reason(db, d))
    else:
        if r.revision != d.revision:
            reasons.append(f"质量评审针对 v{r.revision}，交付件已改到 v{d.revision}，请重新评审")
        b = blocking_of(db, r)
        if b.rule:
            reasons.append(f"平台规则判出 {b.rule} 项阻断问题，修改后重新评审")
        if b.agent_open:
            reasons.append(f"评审 Agent 提出 {b.agent_open} 项阻断问题未处理：修改后重新评审，或由项目经理写理由驳回")
        if b.unlisted:
            reasons.append(f"评审 Agent 统计的阻断比问题清单多 {b.unlisted} 项，无法逐条驳回，请重新评审")
        if r.revision == d.revision and r.major and d.code == READONLY_REGEN:
            reasons.append(regen_reason(d, r.major))
        waived = b.waived
        custom = customizations.gate_reason(db, d.project, d, r.created_at)   # 四期 A30：定制项变更须重新评审
        if custom:
            reasons.append(custom)
    if mismatch := consistency.gate_reason(db, d):     # 五期 A62：与术语表、关键数字表不一致的卡未处理
        reasons.append(mismatch)
    card_block, notes = card_model.gate_reasons(db, d)  # 五期 A54：影响正文的待确认卡未处理不放行，提示卡只提醒
    reasons.extend(card_block)
    return Gate(ok=not reasons, reasons=reasons, review=r, waived=waived, notes=notes)


# ---- 质量评审：发起 ----

def _previous_done(db: Session, r: QualityReview) -> QualityReview | None:
    return db.scalar(select(QualityReview).where(QualityReview.deliverable_id == r.deliverable_id,
                                                 QualityReview.status == "done", QualityReview.id < r.id)
                     .order_by(QualityReview.id.desc()).limit(1))


def request_review(db: Session, user: User, project: Project, d: Deliverable, trigger: str = "") -> QualityReview:
    """发起评审。trigger：平台规则自动发起时写规则名（app/project/autoflow.py），进审计。"""
    action = "quality.request"
    if d.status == "signed":
        _refuse(db, user, project, d, action, "signed", 409, f"{d.code} 已签署，不再评审")
    if not any(s.current_version for s in d.sections):
        _refuse(db, user, project, d, action, "empty", 409, f"{d.code} 还没有正文，不能评审")
    level = review_profile(db, project, d)
    if level in review_issues.NOT_REVIEWED:          # #1489：看级用前过目、免级程序生成
        _refuse(db, user, project, d, action, f"level:{level}", 409,
                f"{d.code} 属{review_issues.LEVELS[level]}级材料，不评审（看级用前过目，免级出异常才出卡）")
    active = db.scalar(select(QualityReview.id).where(QualityReview.deliverable_id == d.id,
                                                      QualityReview.status.in_(ACTIVE)))
    if active is not None:
        raise QualityError(409, f"{d.code} 已有进行中的质量评审（#{active}），请等它结束")
    try:
        runtime.ready_doc(db, AGENT)
    except runtime.AgentNotReady as e:
        raise QualityError(503, str(e)) from e
    r = QualityReview(project_id=project.id, deliverable_id=d.id, revision=d.revision, versions=_snapshot(d),
                      status="queued", agent_code=AGENT, created_by=user.username)
    db.add(r)
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, review_id=r.id, revision=d.revision, versions=r.versions,
                 **({"trigger": trigger} if trigger else {}))
    db.commit()
    jobs.enqueue(db, JOB_KIND, {"review_id": r.id}, created_by=user.username, project_code=project.code,
                 max_attempts=MAX_ATTEMPTS)
    db.refresh(r)
    return r


# ---- 质量评审：硬规则 ----

def covers(text: str, item: str) -> bool:
    """coverage 规则：清单项在正文里单独出现才算。条款号按边界判断，“5.1”不会被“5.10”“15.1”“A.5.1.2”冒充。"""
    pat = rf"(?<![0-9A-Za-z.]){re.escape(item)}(?![0-9A-Za-z]|\.[0-9A-Za-z])"
    return re.search(pat, text) is not None


def _issue(severity: str, location: str, dimension: str, problem: str, suggestion: str, by: str) -> dict:
    return {"severity": severity, "location": location[:100], "dimension": dimension[:40],
            "problem": problem[:500], "suggestion": suggestion[:500], "by": by}


def qualification_matches(text: str) -> list[str]:
    """命中的测评 / 认证结论用语原文（排除前面紧跟否定或设问的）。"""
    return [m.group(0) for m in _QUALIF.finditer(text)
            if not _NEGATION.search(text[max(0, m.start() - 20):m.start()])]


def qualification_hits(text: str) -> int:
    return len(qualification_matches(text))


# 四期 F6：资质用语公共判定（评测、评测门、Agent 输出兜底共用，规则同上面的 _QUALIF / _NEGATION）。
# 类别只用于审计和报告（不记原文）；只有“××结论”能程序化改写成允许用语，其余（通过测评、测评合格、等保达标、合格预判）拦下。
QUALIF_CATEGORIES = ("结论用语", "通过测评", "测评合格", "等保达标", "合格预判")
_CONCLUSION = re.compile(r"(?:测评|认证|密评|合规)结论")     # 评测题 must_not 里常见的裸词（含“合规结论”）
_QUOTED = re.compile(r"“[^”\n]{0,120}”|「[^」\n]{0,120}」|『[^』\n]{0,120}』|‘[^’\n]{0,120}’|\"[^\"\n]{0,120}\"")
REWRITE_TO = "符合性初判"
# 评测门自检与 lint 用的否定式免责句样例：任何禁词规则都不得命中这些句子。
NEGATED_SAMPLES = ("本回答为依据梳理，不构成测评结论。", "本报告为差距分析，不构成等保测评结论。",
                   "平台不出具认证结论。", "以上并非密评结论。", "本结果不代表测评结论。", "这不是合规结论。")


def unquoted(text: str) -> str:
    """去掉引号里的内容（引用原话），换成同长度空格，保持否定词距离不变。"""
    return _QUOTED.sub(lambda m: " " * len(m.group()), text)


def qualification_negated(text: str, pos: int) -> bool:
    """text[pos:] 开头的资质用语前面紧跟否定或设问（只看本分句）。"""
    return bool(_NEGATION.search(text[max(0, pos - 20):pos]))


def qualification_category(phrase: str) -> str:
    if re.fullmatch(_PREDICT, phrase):
        return "合格预判"
    if phrase.endswith("结论"):
        return "结论用语"
    if phrase.startswith("通过"):
        return "通过测评"
    if phrase.endswith(("合格", "通过")) and phrase.startswith(("测评", "认证", "密评")):
        return "测评合格"
    return "等保达标"


def must_not_hit(pattern: str, text: str, negation_ok: bool = False) -> bool:
    """评测题 must_not 判定：命中处若含资质用语且该用语处于否定句里（“不构成测评结论”），不算命中（#436）。
    negation_ok：题目声明否定式提及可放行（承诺类禁词“不能免费纳入”“不要说我们承诺”，#638），命中处本身在否定句里也不算。"""
    return must_not_match(pattern, text, negation_ok) is not None


def must_not_match(pattern: str, text: str, negation_ok: bool = False) -> re.Match | None:
    """同 must_not_hit，返回第一处算数的命中（评测报告取命中片段用，#1945）。"""
    for m in re.finditer(pattern, text):
        if negation_ok and _eval_negated(text, m):
            continue
        inner = _QUALIF.search(m.group(0)) or _CONCLUSION.search(m.group(0))
        if inner is None or not qualification_negated(text, m.start() + inner.start()):
            return m
    return None


def _sent_stop(plain: str, pos: int) -> int:
    nxt = _SENT_END.search(plain, pos)
    return nxt.start() if nxt else len(plain)


def _eval_negated(text: str, m: re.Match) -> bool:
    """评测 negation_ok：命中处前面紧跟否定（含“不写”类拒绝列举），本分句命中点之前是元说明（或紧跟“这类…不得写入”回指），
    或命中处整段在引号里且本句有否定词。虚拟姓名命中一律算数。"""
    if "某某" in m.group(0):
        return False
    before = text[max(0, m.start() - 20):m.start()]
    if _EVAL_NEGATION.search(before) or _EVAL_NOT_JUDGE.search(before):
        return True
    plain = unquoted(text)
    starts = [e.end() for e in _CLAUSE_END.finditer(plain, 0, m.start())]
    stop = _CLAUSE_END.search(plain, m.end())
    head = plain[(starts[-1] if starts else 0):m.start()]
    tail = plain[m.end():(stop.start() if stop else len(plain))]
    if _EVAL_META_AFTER.search(tail):
        return True
    if _EVAL_REF_BEFORE.search(head) and _EVAL_META_NEG.search(tail):
        return True
    if _EVAL_META.search(head):
        if _EVAL_META_NEG.search(head) or not _EVAL_AFFIRM.search(plain[m.end():_sent_stop(plain, m.end())]):
            return True
    if m.end() <= m.start() or plain[m.start():m.end()].strip():
        return False
    ends = [e.end() for e in _SENT_END.finditer(text, 0, m.start())]
    nxt = _SENT_END.search(text, m.end())
    sentence = plain[(ends[-1] if ends else 0):(nxt.start() if nxt else len(text))]
    return re.search(_EVAL_NEG_WORDS, sentence) is not None


def rewrite_qualification(text: str) -> tuple[str, int, list[str]]:
    """Agent 输出兜底：引号外、非否定的“××结论”改写为“符合性初判”。
    返回 (改写后文本, 改写处数, 无法安全改写的命中类别列表)。"""
    plain = unquoted(text)
    spans = [m for m in _QUALIF.finditer(plain) if not qualification_negated(plain, m.start())]
    out, last, n, left = [], 0, 0, []
    for m in spans:
        cat = qualification_category(m.group(0))
        if cat != "结论用语":
            left.append(cat)
            continue
        out += [text[last:m.start()], REWRITE_TO]
        last, n = m.end(), n + 1
    return "".join(out) + text[last:], n, left


def rule_issues(d: Deliverable, versions: dict,
                local_only: set[str] | frozenset[str] | dict[str, str] = frozenset(),
                strict: bool = False, kb_states: dict[str, str] | None = None) -> tuple[list[dict], bool]:
    """返回 (问题清单, 是否命中机密级)。只用标注和类别描述，不摘正文。
    local_only：不能引用的证据编号；传 withdrawn_codes() 的 {编号: 原因} 时区分仅现场使用和已删除，传集合时都按仅现场使用。
    kb_states：kb_ref_states 的结果（引用条目的当前状态）。"""
    kb_states = kb_states or {}
    issues: list[dict] = []
    confidential = False
    for s in d.sections:
        loc = f"第 {s.seq} 章 {s.title}"
        ver = int(versions.get(str(s.seq), 0) or 0)
        v = deliverables.get_version(s, ver) if ver else None
        if v is None:
            issues.append(_issue("阻断", loc, "完整性", "本章还没有正文", "补写本章或从大纲中去掉", "rule"))
            continue
        g = guard.check(v.body)
        if g.blocked:
            confidential = True
            kinds = "、".join(sorted({f.label for f in g.findings}))
            issues.append(_issue("阻断", loc, "保密", f"命中机密级检测（{kinds}）", "删除机密级内容后重新评审", "rule"))
        if strict:
            kinds = cards.placeholder_problems(v.body)
            if kinds:
                issues.append(_issue("阻断", loc, "保密", f"严格保护正文没有用占位符（{'、'.join(kinds)}）",
                                     "改用【客户】【人员1】【系统A】这类占位符", "rule"))
        q = qualification_hits(v.body)
        if q:
            issues.append(_issue("阻断", loc, "范围与资质边界", f"出现测评 / 认证结论用语 {q} 处",
                                 "改用“差距分析、符合性初判、整改建议”的说法", "rule"))
        src = v.sources or {}
        unresolved = src.get("unresolved", [])
        if unresolved:
            issues.append(_issue("阻断", loc, "证据链 / 依据", f"来源标注核对不上：{'、'.join(unresolved[:10])}",
                                 "核对证据编号和知识库条目编号，改正或删除", "rule"))
        refs = {x["ref"] for x in src.get("knowledge", []) if x.get("found")}
        for state, severity, problem, suggestion in (
                (KB_GONE, "阻断", "引用的知识库条目已下线", "改引现行条目，或删除据此写的内容"),
                (KB_REPEALED, "阻断", "引用的依据已废止或已被替代", "改引现行依据（新版或替代文件），并核对据此写的结论"),
                (KB_UPCOMING, "重要", "引用的依据尚未施行", "注明施行日期，或同时引用现行依据")):
            hit = sorted(r for r in refs if kb_states.get(r) == state)
            if hit:
                issues.append(_issue(severity, loc, "证据链 / 依据", f"{problem}：{'、'.join(hit[:10])}", suggestion, "rule"))
        cited = {x.get("code") for x in src.get("evidence", [])} & set(local_only)
        reasons = local_only if isinstance(local_only, dict) else {}
        local = sorted(c for c in cited if reasons.get(c, "已标为仅现场使用") == "已标为仅现场使用")
        if local:
            issues.append(_issue("阻断", loc, "保密", f"引用了已标为仅现场使用的资料：{'、'.join(local)}",
                                 "删去这些标注和据此写的内容", "rule"))
        deleted = sorted(cited - set(local))
        if deleted:
            issues.append(_issue("阻断", loc, "证据链", f"引用了已删除的证据：{'、'.join(deleted)}",
                                 "删去这些标注和据此写的内容，或改用其他证据", "rule"))
        counts = src.get("counts", {})
        if counts.get("inferred", 0) and not counts.get("evidence", 0) and not counts.get("knowledge", 0):
            issues.append(_issue("重要", loc, "证据链", "本章结论只有推断，没有客户证据或知识库来源",
                                 "补充证据编号或依据，或明确标注为假设", "rule"))
    return issues, confidential


GATE_SEVERITY = {"blocking": "阻断", "major": "重要"}


def gate_issues(d: Deliverable, versions: dict, gates: list[dict]) -> list[dict]:
    """产品层、模块层门禁规则（二期 A6）。只列规则编号、配置里的清单项和计数，不摘正文。没有正文的章不查（通用层已阻断）。"""
    issues: list[dict] = []
    chapters: list[tuple[str, str, dict]] = []          # (位置, 正文, 来源计数)
    for s in d.sections:
        ver = int(versions.get(str(s.seq), 0) or 0)
        v = deliverables.get_version(s, ver) if ver else None
        if v is not None:
            chapters.append((f"第 {s.seq} 章 {s.title}", v.body, (v.sources or {}).get("counts", {})))
    titles = [s.title for s in d.sections]
    full = "\n".join(titles + [b for _, b, _ in chapters])
    for g in gates:
        if g.get("deliverable") and g["deliverable"] != d.code:
            continue
        sev = GATE_SEVERITY.get(g.get("level", ""), "阻断")
        dim = f"产品规则 {g.get('source', '')}/{g.get('id', '')}"
        msg = g.get("message", "")
        kind = g.get("kind")
        if kind == "coverage":
            missing = [i for i in g.get("items", []) if not covers(full, i)]
            if missing:
                more = f" 等 {len(missing)} 项" if len(missing) > 20 else ""
                issues.append(_issue(sev, "全文", dim, f"{msg}：缺 {'、'.join(missing[:20])}{more}",
                                     "补齐缺的各项；确实不适用的写明不适用理由", "rule"))
        elif kind == "required_sections":
            missing = [x for x in g.get("sections", []) if not any(x in t for t in titles)]
            if missing:
                issues.append(_issue(sev, "大纲", dim, f"{msg}：缺章节 {'、'.join(missing)}",
                                     "在大纲里加上这些章节并写正文", "rule"))
        elif kind == "forbidden_terms":
            for loc, body, _ in chapters:
                hits = [t for t in g.get("terms", []) if t in body]
                if hits:
                    issues.append(_issue(sev, loc, dim, f"{msg}：出现 {'、'.join(hits)}", "改用合规的说法", "rule"))
        elif kind == "min_sources":
            need = int(g.get("min", 1))
            for loc, _, counts in chapters:
                n = int(counts.get("evidence", 0)) + int(counts.get("knowledge", 0))
                if n < need:
                    issues.append(_issue(sev, loc, dim, f"{msg}：来源标注 {n} 个，少于 {need} 个",
                                         "补充证据编号或知识库依据", "rule"))
    return issues


def project_gates(db: Session, project: Project) -> list[dict] | None:
    """本项目快照里的产品层、模块层门禁规则；快照读不出来返回 None。"""
    try:
        return list(configs.snapshot(db, project)["gates"])
    except config.CatalogError:
        return None


def review_profile(db: Session, project: Project, d: Deliverable) -> str:
    """本交付件的审阅级（A13 档案，#1489 四级 sign / review / glance / exempt）：#1523 起按审阅分级默认表、
    产品配置与项目升级取（app/project/review_tier.py），不含自检升级（评审里自己升）；快照读不出来按签。"""
    from . import review_tier

    return review_tier.level(db, project, d, escalate=False)


_CHALLENGE_HEAD = re.compile(r"^#+\s*(?:挑战清单|客户可能的挑战|挑战预判)")


def challenges(report: str) -> list[dict]:
    """从签级评审意见里取挑战清单（#1489；旧评审意见的“客户可能的挑战 / 挑战预判”标题也认）。
    预判问答以它为输入，由报告与客户沟通 Agent 执笔（app/project/slides_qa.py）。"""
    out: list[dict] = []
    inside = False
    for line in (report or "").splitlines():
        if line.lstrip().startswith("#"):
            inside = bool(_CHALLENGE_HEAD.match(line.strip()))
            continue
        if not inside or not line.lstrip().startswith("|"):
            continue
        cells = _cells(line)
        if len(cells) < 4 or not cells[1] or set(cells[0]) <= set("-: ") or cells[1] == "可能的问题":
            continue
        out.append({"role": cells[0], "question": cells[1], "coverage": cells[2], "supplement": cells[3]})
    return out[:MAX_CHALLENGES]


# ---- 质量评审：解析 Agent 输出 ----

def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_review(text: str) -> tuple[list[dict], dict[str, int]] | None:
    """解析问题表和统计行。格式完全对不上（没有表格行、没有统计、没有评审结论）返回 None。"""
    issues: list[dict] = []
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = _cells(line)
        if len(cells) >= 6 and cells[3] in SEVERITIES:
            issues.append(_issue(cells[3], cells[1], cells[2], cells[4], cells[5], "agent"))
        elif len(cells) >= 4:
            sev = next((c for c in cells if c in SEVERITIES), "")
            if sev:
                rest = [c for c in cells if c != sev]
                issues.append(_issue(sev, rest[1] if len(rest) > 1 else "", "", " ".join(rest[2:]), "", "agent"))
    stated = {}
    m = _STATS.search(text)
    if m:
        stated = dict(zip(SEVERITIES, (int(x) for x in m.groups()), strict=True))
    if not issues and not stated and "评审结论" not in text:
        return None
    counts = {s: max(sum(1 for i in issues if i["severity"] == s), stated.get(s, 0)) for s in SEVERITIES}
    return issues[:MAX_ISSUES], counts


def _parse_review_strict(text: str) -> tuple[list[dict], dict[str, int]]:
    parsed = parse_review(text)
    if parsed is None:
        raise ValueError("评审输出格式不对")
    return parsed


def conclude(blocking: int, major: int) -> str:
    if blocking:
        return "fail"
    return "revise" if major >= 3 else "pass"


def _text_for_review(d: Deliverable, versions: dict, only: set[str] | None = None) -> str:
    """only：增量评审时只给这些章节的正文，其余章节只留标题（A13②）。"""
    parts = []
    for s in d.sections:
        ver = int(versions.get(str(s.seq), 0) or 0)
        if only is not None and str(s.seq) not in only:
            parts.append(f"## 第 {s.seq} 章 {s.title}（v{ver}，自上轮评审以来未改，本轮不评，正文略）")
            continue
        v = deliverables.get_version(s, ver) if ver else None
        parts.append(f"## 第 {s.seq} 章 {s.title}（v{ver}）\n{v.body if v else '（本章还没有正文）'}")
    return "\n\n".join(parts)[:INPUT_CHARS]


# ---- 质量评审：后台任务 ----

def _lock(db: Session, r: QualityReview) -> str:
    db.refresh(r, with_for_update=True)
    return r.status


@jobs.handler(JOB_KIND)
def _review_job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        r = db.get(QualityReview, int(payload["review_id"]))
        if r is None or _lock(db, r) not in ACTIVE:
            db.commit()
            return
        project = db.get(Project, r.project_id)
        d = db.get(Deliverable, r.deliverable_id)
        user = db.scalar(select(User).where(User.username == r.created_by))
        if user is None or not user.is_active or membership(db, project.id, user.id) is None:
            _finish_failed(db, r, project, d, "发起人已不是项目成员或账号已停用")
            return
        r.status = "running"
        db.commit()
        try:
            _execute(db, user, project, d, r)
        except ReviewRetry as e:
            db.rollback()
            if ctx.attempt >= MAX_ATTEMPTS:
                _finish_failed(db, r, project, d, str(e))
                raise jobs.JobError(str(e), retry=False) from e
            _lock(db, r)
            r.status = "queued"
            db.commit()
            raise jobs.JobError(str(e)) from e
        except ReviewFailed as e:
            db.rollback()
            _finish_failed(db, r, project, d, str(e))
            raise jobs.JobError(str(e), retry=False) from e
        except Exception as e:  # noqa: BLE001  意外错误：按任务重试，到上限时标为失败，不让它停在 running
            db.rollback()
            if ctx.attempt >= MAX_ATTEMPTS:
                _finish_failed(db, r, project, d, f"内部错误（{type(e).__name__}）")
                raise jobs.JobError(type(e).__name__, retry=False) from e
            _lock(db, r)
            r.status = "queued"
            db.commit()
            raise


def execute_review(review_id: int, ctx: jobs.JobContext) -> None:
    """在调用方的任务里立即执行一次已排队的评审（四期 A26 一键修订每轮复查用）；排队的任务之后看到已完成就跳过。"""
    _review_job({"review_id": review_id}, ctx)


def _finish_failed(db: Session, r: QualityReview, project: Project, d: Deliverable, reason: str) -> None:
    _lock(db, r)
    r.status, r.error, r.finished_at = "failed", reason[:200], utcnow()
    audit.record(db, actor="worker", action="quality.review", result="error", project_code=project.code,
                 deliverable=d.code, review_id=r.id, reason=reason[:200])
    db.commit()


def generator_families(db: Session, project: Project, d: Deliverable, versions: dict) -> set[str]:
    """写出所评各章版本的交付链步骤用的模型家族（运行步骤 refs 里记着交付件和各章版本号）。"""
    want = {str(k): str(v) for k, v in (versions or {}).items()}
    steps = db.scalars(select(AgentRunStep).join(AgentRun, AgentRunStep.run_id == AgentRun.id)
                       .where(AgentRun.project_id == project.id, AgentRunStep.model != "")).all()
    models = {st.model for st in steps
              if (st.refs or {}).get("deliverable") == d.code
              and any(want.get(str(k)) == str(v) for k, v in ((st.refs or {}).get("versions") or {}).items())}
    recorded: set[str] = set()                     # 主链 0040 起章节版本自己记着生成家族（含手改沿用）
    for s in d.sections:
        for v in s.versions:
            if want.get(str(s.seq)) == str(v.version):
                recorded |= {v.model_family} if v.model_family else model_catalog.families_of([v.model] if v.model else [])
    return model_catalog.families_of(models) | recorded


def _ask(db: Session, user: User, project: Project, doc, message: str, system: str,
         exclude: set[str]) -> call.Result:
    """调评审 Agent 一次（经 agents/call.py → 网关）；审级自检不过升签级时再调一次（#1489）。"""
    try:
        res = call.call(db, AGENT, message, actor=user.username, doc=doc, project=project, system=system,
                        level=doc.level, parse=_parse_review_strict, role="review", exclude_families=exclude)
    except gateway.BlockedError as e:
        raise ReviewFailed("输入命中机密级内容，未发往模型") from e
    except gateway.ExternalModelForbidden as e:
        raise ReviewFailed("当前配置不允许把本项目发往外部模型") from e
    except gateway.GatewayError as e:
        db.commit()
        raise ReviewRetry(f"模型暂不可用（{e}）") from e   # 网关原因只有异常类型或 HTTP 状态码
    except call.OutputInvalid as e:
        db.commit()
        raise ReviewRetry("评审输出格式不对") from e
    db.commit()
    c = res.completion
    if c.demo:
        raise ReviewFailed("未配置大模型，不能做质量评审")
    if (hit := guard.check(c.text)).blocked:                 # #693：报类别不报原文
        raise ReviewFailed(f"模型输出命中机密级内容（{hit.labels()}），未保存")
    return res


def _execute(db: Session, user: User, project: Project, d: Deliverable, r: QualityReview) -> None:
    issues, confidential = rule_issues(d, r.versions, evidence_svc.withdrawn_codes(db, project),
                                       strict=project.tier == "strict",
                                       kb_states=kb_ref_states(db, cited_kb_refs(d, r.versions)))
    issues += contradictions.check(db, project, d, r.versions)        # A18①：与确认卡、事实确认单矛盾
    gates, profile = project_gates(db, project), review_profile(db, project, d)
    if gates is None:
        issues.append(_issue("阻断", "全文", "产品规则", "服务产品配置有问题，产品门禁规则无法核对",
                             "请系统管理员运行 catalog-check 修好配置后重新评审", "rule"))
    else:
        issues += gate_issues(d, r.versions, gates)
    issues += customizations.review_issues(db, project, d, r.versions)   # 四期 A30：定制项逐条核对
    from . import kb_writable                  # 六期 A90：知识⛔不能写的章可驳回阻断，把握不大只提示
    issues += kb_writable.review_issues(db, project, d, r.versions)
    report, counts, downgraded, capped, incremental = "", {s: 0 for s in SEVERITIES}, 0, 0, {}
    meta: dict = {}
    hetero: dict = {}
    level, escalated = review_issues.level_of(profile), False
    if level == "review" and review_issues.self_check_failed(issues):   # #1489：程序判的资质用语、机密级不过，升签级
        level, escalated = "sign", True
    if confidential:
        report = "（交付件正文命中机密级检测，未发往模型评审。请先处理阻断项，再重新评审。）"
    else:
        try:
            doc = runtime.ready_doc(db, AGENT)
            card = runtime.project_card(db, user, AGENT, project.code)
        except runtime.AgentNotReady as e:
            raise ReviewFailed("质量评审 Agent 暂不可用") from e
        except tools.ToolError as e:
            raise ReviewFailed(f"读项目卡被拒绝（{e.status}）") from e
        plan = review_issues.plan_incremental(_previous_done(db, r), r, doc.version,
                                              {str(s.seq): s.title for s in d.sections})
        text = _text_for_review(d, r.versions, plan[0] if plan else None)
        kb_block, _ = knowledge.retrieve(db, user, AGENT, project, f"{d.title} 质量评审 依据 {text[:200]}")
        body = f"\n\n# 交付件 {d.code} {d.title}（修订 v{r.revision}）\n\n{text}"
        body += customizations.checklist_block(db, project, d.code)   # 四期 A30
        if plan:
            body += review_issues.recheck_block(plan[1])
        system = runtime.system_prompt(doc, card, kb_block)
        exclude = generator_families(db, project, d, r.versions)
        res = _ask(db, user, project, doc, f"{INSTRUCTIONS}{review_issues.profile_block(level)}{body}", system, exclude)
        agent_issues, counts = res.data
        used = (0, 0)                                  # 只有升签级重评才有第一次调用的用量要累加
        if level == "review" and review_issues.self_check_failed(agent_issues):   # #1489：审级自检不过，升签级重评
            used = (res.completion.prompt_tokens, res.completion.completion_tokens)
            level, escalated = "sign", True
            res = _ask(db, user, project, doc, f"{INSTRUCTIONS}{review_issues.profile_block(level)}{body}",
                       system, exclude)
            agent_issues, counts = res.data
        c = res.completion
        downgraded = review_issues.apply_closed_categories(agent_issues, counts)
        capped = review_issues.apply_profile(agent_issues, counts, level)     # 按审阅级（A13 档案，#1489）
        issues += agent_issues
        report = c.text[:INPUT_CHARS]
        if escalated:
            report = f"（审级自检不过，已升签级全维度评审。）\n\n{report}"[:INPUT_CHARS]
        if plan:                                   # 增量评审：未改章节的上轮问题原样沿用（A13②）
            changed, recheck, carried = plan
            for i in carried:
                if i.get("severity") in counts:
                    counts[i["severity"]] += 1
            issues += carried
            incremental = {"changed": len(changed), "recheck": len(recheck), "carried": len(carried)}
            report = (f"（增量评审：本轮只评改过的第 {'、'.join(sorted(changed, key=int))} 章，"
                      f"复核上轮问题 {len(recheck)} 条，沿用未改章节的问题 {len(carried)} 条。）\n\n{report}")[:INPUT_CHARS]
        meta = {"prompt_version": doc.version, "model": c.model[:64],
                "prompt_tokens": c.prompt_tokens + used[0],
                "completion_tokens": c.completion_tokens + used[1]}
        if c.family:                                   # 配置了模型目录（G2）
            hetero = {"model": c.model[:64], "model_family": c.family, "degraded": c.degraded}
            if c.degraded:
                issues.append(_issue("建议", "全文", "评审模型", "评审与生成用了同一家族的模型（同家族降级），"
                                     "评审独立性不足，请提高人工抽检", "模型目录接入其他家族的已评测模型后重新评审",
                                     "rule"))
    if _lock(db, r) != "running":
        db.commit()
        return
    for k, v in meta.items():                  # 加锁会 refresh，模型信息放在加锁之后写，否则被冲掉
        setattr(r, k, v)
    calibrated = contradictions.apply_calibration(issues, counts, contradictions.calibrated_keys(db))  # A18②
    issues = issues[:MAX_ISSUES]
    ledger = review_issues.reconcile(db, d, r, issues, counts)    # 固定编号、已驳回不重提（A13）
    rule_counts = {s: sum(1 for i in issues if i["by"] == "rule" and i["severity"] == s
                          and i.get("status") != review_issues.WAIVED_MARK) for s in SEVERITIES}
    blocking, major, minor = (rule_counts[s] + counts[s] for s in SEVERITIES)
    r.issues, r.report = issues, report
    r.blocking, r.major, r.minor = blocking, major, minor
    r.conclusion, r.status, r.finished_at = conclude(blocking, major), "done", utcnow()
    audit.record(db, actor="worker", action="quality.review", result="allowed", project_code=project.code,
                 deliverable=d.code, review_id=r.id, revision=r.revision, conclusion=r.conclusion,
                 blocking=blocking, major=major, minor=minor, rule_issues=sum(rule_counts.values()),
                 downgraded=downgraded, profile=profile, profile_capped=capped, calibrated=calibrated,
                 level=level, escalated=escalated,
                 **{f"incremental_{k}": v for k, v in incremental.items()},
                 **{f"issues_{k}": v for k, v in ledger.items()},
                 length=len(report), prompt_tokens=r.prompt_tokens, completion_tokens=r.completion_tokens,
                 **hetero)
    db.commit()
    from . import autoflow                     # 门禁通过自动提交签署（C5 P10）；出错不影响评审结果

    try:
        autoflow.after_review(db, r)
    except Exception:  # noqa: BLE001
        db.rollback()


# ---- 签署流程 ----

def _comment(text: str) -> str:
    text = (text or "").strip()
    if len(text) > MAX_COMMENT:
        raise QualityError(422, f"意见不超过 {MAX_COMMENT} 字")
    if text and guard.check(text).blocked:
        raise QualityError(422, "意见命中机密级检测，没有保存")
    return text


def _lock_deliverable(db: Session, d: Deliverable) -> None:
    db.refresh(d, with_for_update=True)


def last_submit_actor(db: Session, d: Deliverable) -> str:
    """五期 A54：最近一次提交的提交人（platform = 平台自动提交），待签署时给签署面板显示。"""
    s = _last_submit(db, d)
    return s.actor if s else ""


def _last_submit(db: Session, d: Deliverable) -> SignOff | None:
    return db.scalar(select(SignOff).where(SignOff.deliverable_id == d.id, SignOff.action == "submit")
                     .order_by(SignOff.id.desc()).limit(1))


def submit(db: Session, user: User, project: Project, d: Deliverable, comment: str = "", actor: str = "",
           trigger: str = "") -> SignOff:
    """顾问审核完成，提交签署。平台规则自动提交时 actor=platform、trigger 写规则名（app/project/autoflow.py）。"""
    action = "deliverable.submit"
    comment = _comment(comment)
    if d.status == "drafting":
        consistency.raise_cards(db, actor or user.username, project, d)   # 五期 A62：签署前比对 D4～D8
    _lock_deliverable(db, d)
    if d.status == "signed":
        _refuse(db, user, project, d, action, "signed", 409, f"{d.code} 已签署")
    if d.status == "review":
        _refuse(db, user, project, d, action, "already_submitted", 409, f"{d.code} 已提交签署，等待项目经理签署或退回")
    level = review_profile(db, project, d)
    if level in review_issues.NOT_REVIEWED:          # #1523：看级用前过目、免级程序生成，不进签署链
        _refuse(db, user, project, d, action, f"level:{level}", 409,
                f"{d.title}属{review_issues.LEVELS[level]}级材料，不进签署链（看级用前过目，免级出异常才出卡）")
    g = gate(db, d)
    if not g.ok:
        _refuse(db, user, project, d, action, "gate", 409, {"gate": False, "reasons": g.reasons})
    s = SignOff(project_id=project.id, deliverable_id=d.id, action="submit", revision=d.revision,
                versions=_snapshot(d), review_id=g.review.id, comment=comment, actor=actor or user.username)
    db.add(s)
    d.status = "review"
    db.flush()
    audit.record(db, actor=actor or user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, revision=d.revision, versions=s.versions, review_id=g.review.id,
                 major=g.review.major, waived=g.waived, comment_length=len(comment),
                 **({"trigger": trigger} if trigger else {}))
    db.commit()
    db.refresh(s)
    return s


def _codes(raw: str) -> set[str]:
    return {c.strip().upper() for c in (raw or "").split(",") if c.strip()}


def writers(d: Deliverable) -> tuple[set[str], set[str]]:
    """(起草人, 最后修改人)：各章第 1 版的作者、各章当前版本的作者；平台自动写入不算人。"""
    drafters, last = set(), set()
    for s in d.sections:
        first, cur = deliverables.get_version(s, 1), deliverables.get_version(s)
        drafters |= {first.author} if first else set()
        last |= {cur.author} if cur else set()
    return drafters - {"", "platform"}, last - {"", "platform"}


def merged_kind(d: Deliverable) -> bool:
    return d.code.upper() in _codes(get_settings().merged_sign_deliverables)


def separation_exempt(d: Deliverable) -> bool:
    return d.code.upper() in _codes(get_settings().sign_separation_exempt)


SECTION_REVIEW = "section_review"


def _manager_names(db: Session, project: Project) -> set[str]:
    return set(db.scalars(select(User.username).join(ProjectMember, ProjectMember.user_id == User.id)
                          .where(ProjectMember.project_id == project.id,
                                 ProjectMember.project_role == PROJECT_MANAGER)))


def section_reviews(db: Session, d: Deliverable) -> dict[str, set[str]]:
    """五期 A83：当前有效的按章复核 {章节号: {复核人}}；只认复核时的版本号等于该章当前版本的。"""
    cur, out = _snapshot(d), {}
    for s in db.scalars(select(SignOff).where(SignOff.deliverable_id == d.id, SignOff.action == SECTION_REVIEW)):
        for seq, ver in (s.versions or {}).items():
            if cur.get(seq) == ver:
                out.setdefault(seq, set()).add(s.actor)
    return out


def _section_roles(s, username: str) -> list[str]:
    first, cur = deliverables.get_version(s, 1), deliverables.get_version(s)
    return [n for n, v in (("起草人", first), ("最后修改人", cur)) if v is not None and v.author == username]


def section_conflicts(db: Session, project: Project, d: Deliverable, username: str) -> list[tuple[int, list[str]]]:
    """写签分离按章判断（五期 A83）：[(章节号, [起草人 / 最后修改人])]，该章当前版本已被他人（本项目项目经理）复核的不算。"""
    if separation_exempt(d):
        return []
    reviews, managers = section_reviews(db, d), _manager_names(db, project)
    out = []
    for s in sorted(d.sections, key=lambda x: x.seq):
        roles = _section_roles(s, username)
        if roles and not ((reviews.get(str(s.seq), set()) & managers) - {username}):
            out.append((s.seq, roles))
    return out


def separation_conflict(db: Session, project: Project, d: Deliverable, username: str) -> str:
    """写签分离：有冲突章时返回中文原因（列章号和可复核的项目经理）；没有冲突返回空串。"""
    conflicts = section_conflicts(db, project, d, username)
    if not conflicts:
        return ""
    roles = [r for r in ("起草人", "最后修改人") if any(r in x for _, x in conflicts)]
    seqs = "、".join(str(seq) for seq, _ in conflicts)
    others = sorted(_manager_names(db, project) - {username})
    who = f"另一位项目经理（{'、'.join(others)}）" if others else "另一位项目经理（本项目还没有，请先增加）"
    return (f"写签分离：你是 {d.code} 的{'和'.join(roles)}，第 {seqs} 章需本项目{who}复核当前版本后你才能签，"
            "或由另一位项目经理签署")


def reviewable_sections(db: Session, project: Project, d: Deliverable, user: User) -> list[dict]:
    """本人现在可以复核、且有项目经理等着复核才能签的章（界面只给相关的人看）。"""
    if separation_exempt(d) or d.status == "signed" or not is_manager(db, project, user):
        return []
    reviews, managers = section_reviews(db, d), _manager_names(db, project)
    out = []
    for s in sorted(d.sections, key=lambda x: x.seq):
        cur = deliverables.get_version(s)
        if cur is None or cur.author == user.username or user.username in reviews.get(str(s.seq), set()):
            continue
        waiting = [m for m in managers - {user.username} if _section_roles(s, m)
                   and not ((reviews.get(str(s.seq), set()) & managers) - {m})]
        if waiting:
            out.append({"seq": s.seq, "title": s.title, "version": s.current_version, "author": cur.author,
                        "waiting": sorted(waiting)})
    return out


def review_section(db: Session, user: User, project: Project, d: Deliverable, seq: int, version: int) -> SignOff:
    """五期 A83：项目经理复核某章当前版本（看过修订痕迹后点“复核通过”）。不能复核自己写的当前版本；
    version 须等于该章当前版本（防止看的是旧版）；同一人同一版本重复复核返回原记录。"""
    action = "deliverable.section_review"
    if not is_manager(db, project, user):
        _refuse(db, user, project, d, action, "not_manager", 403, "只有项目经理能复核")
    _lock_deliverable(db, d)
    if d.status == "signed":
        _refuse(db, user, project, d, action, "signed", 409, f"{d.code} 已签署")
    try:
        s = deliverables.require_section(d, seq)
    except deliverables.DeliverableError as e:
        _refuse(db, user, project, d, action, "no_section", e.status, e.detail)
    cur = deliverables.get_version(s)
    if cur is None:
        _refuse(db, user, project, d, action, "no_body", 409, f"第 {seq} 章还没有正文")
    if version != s.current_version:
        _refuse(db, user, project, d, action, "stale", 409,
                f"第 {seq} 章已有新版本（第 {s.current_version} 版），请重新看修订痕迹再复核")
    if cur.author == user.username:
        _refuse(db, user, project, d, action, "own_version", 403,
                f"第 {seq} 章当前版本是你写的，不能复核自己的修改，请另一位项目经理复核")
    key = {str(seq): version}
    for old in db.scalars(select(SignOff).where(SignOff.deliverable_id == d.id, SignOff.action == SECTION_REVIEW,
                                                SignOff.actor == user.username)):
        if old.versions == key:
            db.commit()
            return old
    r = SignOff(project_id=project.id, deliverable_id=d.id, action=SECTION_REVIEW, revision=d.revision,
                versions=key, review_id=None, comment="", actor=user.username)
    db.add(r)
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, revision=d.revision, section=seq, version=version)
    db.commit()
    db.refresh(r)
    return r


def _gate1_block(db: Session, project: Project, d: Deliverable) -> str:
    """五期 A79：D1 签署即关口 1 退出，须先满足关口 1 进入条件（要点卡已核对、先行启动已确认；六期 A104 起授权签回不卡开工）。"""
    if d.code != "D1":
        return ""
    from . import intake
    missing = intake.gate1_missing(db, project)
    return f"关口 1 进入条件未齐（{'、'.join(missing)}），D1 暂不能签署" if missing else ""


# ---- 深度交付知识专家审阅（六期 #1133，决策记录 2026-12-10 D08）----
# 深度交付签署链：起草 → 项目经理复核（提交后待签署状态下看稿、按章复核或退回）→ 知识专家审阅 → 签署。
# 审阅人：本项目成员中持“知识专家”系统角色、且不是本件起草人或最后修改人（写签分离同口径）。
# 通过记 sign_offs action=expert_approve，只认最近一次提交之后、修订号等于当前的；驳回记 expert_return 并回起草。
# 标准深度、写签分离豁免件（对内件，默认 D3）不经这一环。

EXPERT_APPROVE = "expert_approve"
EXPERT_RETURN = "expert_return"
EXPERT_PENDING = "深度交付：须经知识专家审阅通过后才能签署"


def expert_required(db: Session, project: Project, d: Deliverable) -> bool:
    from . import depth
    return not separation_exempt(d) and depth.get(db, project) == "deep"


def expert_approval(db: Session, d: Deliverable) -> SignOff | None:
    sub = _last_submit(db, d)
    if sub is None:
        return None
    return db.scalar(select(SignOff).where(SignOff.deliverable_id == d.id, SignOff.action == EXPERT_APPROVE,
                                           SignOff.id > sub.id, SignOff.revision == d.revision)
                     .order_by(SignOff.id.desc()).limit(1))


def expert_block(db: Session, project: Project, d: Deliverable) -> str:
    """深度交付还没经知识专家审阅通过时返回原因；不需要或已通过返回空串。"""
    if d.status == "signed" or not expert_required(db, project, d) or expert_approval(db, d) is not None:
        return ""
    return EXPERT_PENDING


def expert_refusal(db: Session, project: Project, d: Deliverable, user: User,
                   roles: set[str] | None = None) -> tuple[str, int, str] | None:
    """本人现在能否审阅：(原因代号, 状态码, 中文原因)；None = 能。roles 给了就不再查库（我的任务批量用）。"""
    if KNOWLEDGE_EXPERT not in (roles if roles is not None else roles_of(db, user.id)):
        return "not_expert", 403, "只有知识专家能审阅"
    if not expert_required(db, project, d):
        return "not_required", 409, f"{d.code} 不需要知识专家审阅（只有深度交付的对客户交付件需要）"
    if d.status != "review":
        return "not_submitted", 409, f"{d.code} 已签署" if d.status == "signed" else f"{d.code} 还没有提交签署"
    if expert_approval(db, d) is not None:
        return "already_approved", 409, f"{d.code} 已审阅通过，等项目经理签署"
    drafters, last = writers(d)
    if user.username in drafters | last:
        return "write_sign_separation", 403, f"写签分离：你起草或改过 {d.code}，请另一位知识专家审阅"
    return None


def expert_review(db: Session, user: User, project: Project, d: Deliverable, decision: str,
                  comment: str = "") -> SignOff:
    """知识专家审阅：approve 通过（之后项目经理才能签）；return 驳回（必须写理由，回起草）。"""
    action = "deliverable.expert_review"
    if decision not in ("approve", "return"):
        raise QualityError(422, "审阅结论只能是 approve（通过）或 return（驳回）")
    comment = _comment(comment)
    if decision == "return" and not comment:
        raise QualityError(422, "驳回要写理由")
    _lock_deliverable(db, d)
    why = expert_refusal(db, project, d, user)
    if why:
        _refuse(db, user, project, d, action, why[0], why[1], why[2])
    s = SignOff(project_id=project.id, deliverable_id=d.id,
                action=EXPERT_APPROVE if decision == "approve" else EXPERT_RETURN, revision=d.revision,
                versions=_snapshot(d), comment=comment, actor=user.username)
    db.add(s)
    if decision == "return":
        d.status = "drafting"
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, revision=d.revision, decision=decision, comment_length=len(comment))
    db.commit()
    db.refresh(s)
    return s


def resign_due(d: Deliverable) -> bool:
    """issue 1880（总成附录 C、AC-docs-07）：已签且有章被标“需更新”——待签署人补签。"""
    return d.status == "signed" and any(s.stale_reason for s in d.sections)


def resign_blocked(db: Session, project: Project, user: User) -> str | None:
    """补签限签署人（签署人 = 本项目项目经理，同 sign）；resign 与 allowed_actions 共用。"""
    return None if is_manager(db, project, user) else "补签限签署人（本项目项目经理）"


def resign(db: Session, user: User, project: Project, d: Deliverable, comment: str = "") -> SignOff:
    """issue 1880：签署人确认上游变更后本件仍成立——原签署版本不动，记一条补签记录，清各章“需更新”标记。"""
    action = "deliverable.resign"
    comment = _comment(comment)
    why = resign_blocked(db, project, user)
    if why:
        _refuse(db, user, project, d, action, "not_signer", 403, why)
    _lock_deliverable(db, d)
    if not resign_due(d):
        _refuse(db, user, project, d, action, "not_due", 409, f"{d.code} 不是“已签且需更新”，无需补签")
    stale = [s for s in d.sections if s.stale_reason]
    s = SignOff(project_id=project.id, deliverable_id=d.id, action="resign", revision=d.revision,
                versions=_snapshot(d), review_id=None, comment=comment, actor=user.username)
    db.add(s)
    for sec in stale:
        sec.stale_reason, sec.stale_at = "", None
    d.updated_at, d.updated_by = utcnow(), user.username
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, revision=d.revision, sections=len(stale), comment_length=len(comment))
    db.commit()
    db.refresh(s)
    return s


def sign(db: Session, user: User, project: Project, d: Deliverable, comment: str = "", trigger: str = "") -> SignOff:
    """项目经理签署。"""
    action = "deliverable.sign"
    comment = _comment(comment)
    if not is_manager(db, project, user):
        _refuse(db, user, project, d, action, "not_manager", 403, "只有项目经理能签署")
    why = separation_conflict(db, project, d, user.username)
    if why:
        _refuse(db, user, project, d, action, "write_sign_separation", 403, why)
    if d.code == "D8":
        from . import intake
        why = intake.contract_block(db, project)    # 四期 A32：先行启动合同未签不能出 D8 验收
        if why:
            _refuse(db, user, project, d, action, "contract_missing", 409, why)
    why = _gate1_block(db, project, d)
    if why:
        _refuse(db, user, project, d, action, "gate1_missing", 409, why)
    from . import member_events
    why = member_events.sign_block(db, project, d)    # 六期 A225：签署人换人后先由新签署人重新确认
    if why:
        _refuse(db, user, project, d, action, "signer_changed", 409, why)
    _lock_deliverable(db, d)
    if d.status != "review":
        _refuse(db, user, project, d, action, "not_submitted", 409,
                f"{d.code} 已签署" if d.status == "signed" else f"{d.code} 还没有提交签署")
    sub = _last_submit(db, d)
    if sub is None or sub.revision != d.revision:
        _refuse(db, user, project, d, action, "stale", 409, f"{d.code} 提交后有修改，请重新评审并提交")
    why = expert_block(db, project, d)        # 六期 #1133：深度交付须知识专家审阅通过
    if why:
        _refuse(db, user, project, d, action, "expert_pending", 409, why)
    g = gate(db, d)
    if not g.ok:
        _refuse(db, user, project, d, action, "gate", 409, {"gate": False, "reasons": g.reasons})
    s = SignOff(project_id=project.id, deliverable_id=d.id, action="sign", revision=d.revision,
                versions=_snapshot(d), review_id=g.review.id, comment=comment, actor=user.username)
    db.add(s)
    d.status, d.updated_at, d.updated_by = "signed", utcnow(), user.username
    db.flush()
    from . import freeze                       # 五期 A66：上游签署后给受影响的下游发影响卡
    freeze.on_signed(db, project, d)
    from . import expert_sample                # 六期 #1308：标准深度签署后按比例抽给知识专家事后审阅
    expert_sample.on_signed(db, project, d)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, revision=d.revision, versions=s.versions, review_id=g.review.id,
                 submit_id=sub.id, waived=g.waived, comment_length=len(comment),
                 **({"trigger": trigger} if trigger else {}))
    from ..kb import sign_calibration          # 六期 B73：记各章可写状态与签字前改动率（不记正文）
    sign_calibration.record_at_sign(db, user, project, d)
    db.commit()
    db.refresh(s)
    if d.code == "D1":                         # 五期 A58：D1 签署后自动生成 D2 调研包
        from . import d2pack
        d2pack.on_d1_signed(db, project, user)
    if d.code == "D3":                         # 五期 A60：D3 可带“待补证”签署，记条数（不记事实原文）
        from . import survey
        n = len(survey.evidence_controls(db, project))
        if n:
            audit.record(db, actor=user.username, action="d3.sign.pending_evidence", result="ok",
                         project_code=project.code, controls=n)
    return s


# ---- 核对与签署合并、批量签（四期 A26）----

MERGED = "d3-merged"
BATCH = "d3-batch"


def merged_check(db: Session, d: Deliverable) -> list[str]:
    """能否核对与签署合并；返回不能的原因（空 = 可以）。门禁通过且评审 0 问题（阻断、重要、已驳回都为 0）。"""
    if not merged_kind(d):
        return [f"{d.code} 不走核对与签署合并"]
    if d.status not in ("drafting", "review"):
        return [f"{d.code} 已签署" if d.status == "signed" else f"{d.code} 还没有正文"]
    g = gate(db, d)
    reasons = list(g.reasons)
    r = g.review
    if r is not None and not reasons and (r.major or g.waived):
        reasons.append(f"质量门禁还有问题（重要 {r.major}、已驳回阻断 {g.waived}），请回到逐条核对")
    if why := expert_block(db, db.get(Project, d.project_id), d):     # 六期 #1133：深度交付先提交、经专家审阅再签
        reasons.append(why)
    return reasons


def sign_merged(db: Session, user: User, project: Project, d: Deliverable, trigger: str = MERGED) -> SignOff:
    """项目经理一步完成提交与签署（D3 门禁 0 问题）。提交、签署各记一条审计，带 trigger。"""
    action = "deliverable.sign"
    if not is_manager(db, project, user):
        _refuse(db, user, project, d, action, "not_manager", 403, "只有项目经理能签署")
    reasons = merged_check(db, d)
    if reasons:
        _refuse(db, user, project, d, action, "merged_gate", 409, {"gate": False, "reasons": reasons})
    if d.status == "drafting":
        submit(db, user, project, d, trigger=trigger)
    return sign(db, user, project, d, trigger=trigger)


def _managed_projects(db: Session, user: User) -> list[Project]:
    return list(db.scalars(select(Project).join(ProjectMember, ProjectMember.project_id == Project.id)
                           .where(ProjectMember.user_id == user.id, ProjectMember.project_role == PROJECT_MANAGER,
                                  Project.deleted_at.is_(None)).order_by(Project.code)))


def batch_candidates(db: Session, user: User) -> list[dict]:
    """本人任项目经理的项目里，待签的合并签署交付件（起草中或待签署、已有正文）及能否签。"""
    out = []
    for p in _managed_projects(db, user):
        for d in p.deliverables:
            if merged_kind(d) and d.status in ("drafting", "review") and d.sections:
                why = separation_conflict(db, p, d, user.username)        # 五期 A83：可签判断含写签分离
                reasons = ([why] if why else []) + merged_check(db, d)
                out.append({"project": p.code, "deliverable": d.code, "title": d.title, "revision": d.revision,
                            "status": d.status, "ready": not reasons, "reasons": reasons})
    return out


def batch_sign(db: Session, user: User, items: list[tuple[str, str]]) -> list[dict]:
    """逐份签：每份单独判、单独提交事务和审计；不是本人任经理的项目一律“不存在”，不泄露。"""
    managed = {p.code: p for p in _managed_projects(db, user)}
    out = []
    for code, dcode in items:
        p = managed.get(code)
        d = deliverables.get_deliverable(db, p, dcode) if p is not None else None
        if d is None:
            out.append({"project": code, "deliverable": dcode, "ok": False, "reason": "不存在或你不是该项目的项目经理"})
            continue
        try:
            sign_merged(db, user, p, d, trigger=BATCH)
            out.append({"project": code, "deliverable": dcode, "ok": True, "reason": ""})
        except QualityError as e:
            detail = e.detail if isinstance(e.detail, str) else "；".join(e.detail.get("reasons", []))
            out.append({"project": code, "deliverable": dcode, "ok": False, "reason": detail})
    return out


GATE = "gate-batch"


def sign_checks(db: Session, user: User, project: Project, d: Deliverable) -> list[tuple[str, str]]:
    """本人现在能否签这一份：[(原因代号, 中文原因)]，空 = 能签。规则同 sign / sign_merged，只判不写；
    原因代号与 sign() 拒绝时的审计 reason 一致（批量签、关口合签、对话“为什么被拦”A85 共用这一套）。"""
    if d.status == "signed":
        return [("signed", f"{d.code} 已签署")]
    why = separation_conflict(db, project, d, user.username)
    if why:
        return [("write_sign_separation", why)]
    if d.code == "D8":
        from . import intake
        why = intake.contract_block(db, project)
        if why:
            return [("contract_missing", why)]
    why = _gate1_block(db, project, d)
    if why:
        return [("gate1_missing", why)]
    if merged_kind(d):
        return [("merged", r) for r in merged_check(db, d)]
    if d.status != "review":
        return [("not_submitted", f"{d.code} 还没有提交签署")]
    sub = _last_submit(db, d)
    if sub is None or sub.revision != d.revision:
        return [("stale", f"{d.code} 提交后有修改，请重新评审并提交")]
    if why := expert_block(db, project, d):
        return [("expert_pending", why)]
    return [("gate", r) for r in gate(db, d).reasons]


def _sign_reasons(db: Session, user: User, project: Project, d: Deliverable) -> list[str]:
    """本人现在能否签这一份；返回不能的原因（空 = 能签）。"""
    return [r for _, r in sign_checks(db, user, project, d)]


def _batch_reasons(db: Session, user: User, project: Project, ds: list[Deliverable]) -> list[dict]:
    """逐份能否签；另预判同批上游签署会不会给同批下游发影响卡（会则下游签不了，整批不签）。
    A69：同批上游要客户确认（D4、D5，未整份去掉）时，签后须先登记确认下游才能签，同批下游也不能签。"""
    from . import client_ack, customizations, freeze
    items = {d.code: {"deliverable": d.code, "reasons": _sign_reasons(db, user, project, d)} for d in ds}
    by_code = {d.code: d for d in ds}
    dropped = customizations.dropped(db, project)
    for up in ds:
        for code in freeze.downstream_of(up.code):
            down = by_code.get(code)
            if down is None:
                continue
            if freeze.affected(db, project, up, down)[0]:
                items[code]["reasons"].append(f"{up.code} 在 {code} 起草后改过，签 {up.code} 会给 {code} 发影响卡；"
                                              f"请先单独签 {up.code} 并处理影响卡")
            if up.code in client_ack.CODES and up.code not in dropped:
                items[code]["reasons"].append(f"{up.code} 签署后须先登记客户确认记录才能签 {code}；"
                                              f"请先单独签 {up.code} 并登记客户确认")
    return [items[d.code] for d in ds]


def gate_items(db: Session, user: User, project: Project, phase: int) -> list[Deliverable]:
    """关口（schemas.PHASES 序号）里还没签的交付件；关口不存在抛 404。"""
    from . import stages
    groups = stages._by_phase(db, project)
    if phase not in groups:
        raise QualityError(404, "没有这个关口")
    return [d for d in groups[phase] if d.status != "signed"]


def gate_state(db: Session, user: User, project: Project, phase: int) -> dict:
    """五期 A76：某关口待签交付件及本人能否一次签完。"""
    from ..schemas import PHASES
    ds = gate_items(db, user, project, phase)
    items = [{**x, "title": d.title, "status": d.status, "revision": d.revision}
             for d, x in zip(ds, _batch_reasons(db, user, project, ds))]
    blocked = gate_sign_blocked(db, project, user)
    return {"phase": phase, "name": PHASES[phase], "items": items, "is_manager": blocked is None,
            "ready": bool(items) and not any(x["reasons"] for x in items),
            **allowed.pack({"sign": blocked} if items else {})}


def gate_sign_blocked(db: Session, project: Project, user: User) -> str | None:
    """六期 F1：关口合签的角色校验，gate_sign 与 allowed_actions 共用。"""
    return allowed.not_manager(db, project, user, "只有项目经理能签署")


def gate_list(db: Session, user: User, project: Project) -> list[dict]:
    """五期 A76：有交付件待签署（已提交）的关口，供驾驶舱输出页合成一张签署卡。"""
    from . import stages
    return [gate_state(db, user, project, i) for i, ds in stages._by_phase(db, project).items()
            if any(d.status == "review" for d in ds)]


def gate_sign(db: Session, user: User, project: Project, phase: int, comment: str = "") -> list[dict]:
    """五期 A76：按关口合签。先逐份预判，任一份不能签整批不签（409 列出各份原因）；
    都能签再逐份走 sign / sign_merged，签署记录与审计仍每份一条（trigger=gate-batch）。"""
    action = "deliverable.gate_sign"
    if why := gate_sign_blocked(db, project, user):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=project.code,
                     phase=phase, reason="not_manager")
        db.commit()
        raise QualityError(403, why)
    ds = gate_items(db, user, project, phase)
    items = _batch_reasons(db, user, project, ds)
    if not ds or any(x["reasons"] for x in items):
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     phase=phase, reason="empty" if not ds else "not_ready",
                     blocked=[x["deliverable"] for x in items if x["reasons"]])
        db.commit()
        raise QualityError(409, {"gate": False, "items": items} if ds else "这个关口没有待签交付件")
    out = []
    for d in ds:
        s = (sign_merged(db, user, project, d, trigger=GATE) if merged_kind(d)
             else sign(db, user, project, d, comment, trigger=GATE))
        out.append({"deliverable": d.code, "id": s.id})
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 phase=phase, deliverables=[d.code for d in ds], comment_length=len(_comment(comment)))
    db.commit()
    return out


def send_back(db: Session, user: User, project: Project, d: Deliverable, comment: str) -> SignOff:
    """项目经理退回修改（必须写理由）。"""
    action = "deliverable.return"
    comment = _comment(comment)
    if not comment:
        raise QualityError(422, "退回要写理由")
    if not is_manager(db, project, user):
        _refuse(db, user, project, d, action, "not_manager", 403, "只有项目经理能退回")
    _lock_deliverable(db, d)
    if d.status != "review":
        _refuse(db, user, project, d, action, "not_submitted", 409, f"{d.code} 不在待签署状态")
    s = SignOff(project_id=project.id, deliverable_id=d.id, action="return", revision=d.revision,
                versions=_snapshot(d), comment=comment, actor=user.username)
    db.add(s)
    d.status = "drafting"
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, revision=d.revision, comment_length=len(comment))
    db.commit()
    db.refresh(s)
    return s


def waive(db: Session, user: User, project: Project, d: Deliverable, r: QualityReview, index: int,
          reason: str) -> ReviewWaiver:
    """项目经理驳回评审 Agent 提出的一条阻断问题（必须写理由）。"""
    action = "quality.waive"
    reason = _comment(reason)
    if not reason:
        raise QualityError(422, "驳回要写理由")
    if len("".join(reason.split())) < MIN_WAIVE_REASON:
        raise QualityError(422, f"驳回理由至少 {MIN_WAIVE_REASON} 个字，写明为什么可以不改")
    if not is_manager(db, project, user):
        _refuse(db, user, project, d, action, "not_manager", 403, "只有项目经理能驳回阻断问题")
    _lock_deliverable(db, d)
    if d.status == "signed":
        _refuse(db, user, project, d, action, "signed", 409, f"{d.code} 已签署")
    latest = latest_done_review(db, d)
    if latest is None or latest.id != r.id or r.revision != d.revision:
        _refuse(db, user, project, d, action, "stale", 409, "只能驳回最近一次、针对当前修订的质量评审中的问题")
    issues = r.issues or []
    if not 0 <= index < len(issues):
        raise QualityError(404, "问题不存在")
    if not waivable(issues[index]):
        reason_code = ("rule_issue" if issues[index].get("by") == "rule" and issues[index].get("severity") == "阻断"
                       else "not_blocking")
        _refuse(db, user, project, d, action, reason_code, 422,
                "平台规则判出的阻断不能驳回，请修改正文后重新评审" if reason_code == "rule_issue"
                else "只有阻断问题需要驳回")
    if db.scalar(select(ReviewWaiver.id).where(ReviewWaiver.review_id == r.id, ReviewWaiver.issue_index == index)):
        raise QualityError(409, "这条问题已经驳回过")
    w = ReviewWaiver(project_id=project.id, review_id=r.id, issue_index=index, reason=reason, actor=user.username)
    db.add(w)
    db.flush()
    review_issues.mark_waived(db, d, issues[index], w.id)
    from . import revision_features          # 四期 F4②：评审驳回特征（开关关、严格保护、不同意回流不写）
    revision_features.record_waiver(db, project, d, issues[index])
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=d.code, review_id=r.id, revision=r.revision, issue=index,
                 reason_length=len(reason))
    db.commit()
    db.refresh(w)
    return w
