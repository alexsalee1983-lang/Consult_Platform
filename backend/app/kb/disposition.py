"""知识在审逐条定去向（六期 #2186，负责人 2026-12-25 拍板）。

每个在审版本（含非 SRC）只算一个去向，五种之一：
  auto_publish 自动发布（照常抽检）/ agent_fill Agent 补全 / refetch 重采 / reject 驳回 / manual 人工卡。
不变式：各去向条数之和 == 在审总数，“无去向” == 0（tests/test_kb_disposition.py）。

classify 只判去向、出理由（人工卡上写 Agent 已做什么、卡在哪）；execute（P1，worker 每小时）按去向执行，
每个版本只在去向变化的那一小时动作一次（状态记在 reviewer=platform:disposition 的审核记录里）：
  驳回 → 平台驳回；重采 → 原网址记一条缺口信号进下发包（拍板 3），超过 REFETCH_DAYS 仍找不到原件即驳回下线；
  Agent 补全 → SRC 排积压回扫（机密级卡点先按现行 guard 重检放回），非 SRC 排知识审核 Agent；
  人工卡 → 理由写进记录；自动发布 → 排积压回扫走同一发布口径。
Agent 补全 / 自动发布停留超过 STALE_DAYS 仍没进展的升级：SRC 原件找不到 → 重采，其余 → 人工卡，不会永远停在在审。
审计、日志不记原文，只记条数。

#2242（负责人 12-26“加速”，决策 1222b / 1225）：人工卡按原因分类（MANUAL_REASONS），summary / 审计按原因报数；
能由知识审核 Agent 按清单判的不再直接扔人工——依据为空但适用 Agent 的先交 Agent（审核里先补依据，#2055），
Agent 上次没判成（模型不可用、出错、解析不了）或只因自动发布暂停转人工的，按 AGENT_RETRY 次重排 Agent 审核。
只有须人担责的（HUMAN_REASONS：已有人工意见 / 抽检退回、公司经验认可、不适用 Agent 的公司做法）才是“须人”，
其余人工卡是 Agent 已做过、卡在例外上的。

#2270 N3（负责人 2026-12-27“三条都同意”）：文号永久卡点规则化，不再进人工卡。原文确实没有文号的已由 B87 口径
（Agent 答原文没有、程序 codeless_ok 复核）标“参考，不作现行依据”发布；现行口径下仍卡在文号上的，
有白名单原网址发采集机重采一次（REFETCH_DAYS 内仍不过即驳回下线），没有原网址的驳回。资质用语卡点仍留人工。
summary 的 fill_code_by 按 code_check 类别报这批的分布（只记类别与条数）。
#2298 N10（负责人 12-27“按建议”，#2263 第 3 项）：文号卡点按原件一次处置——同一原件（名称、sha256）有补全通过、
文号已核定的记录，其余只卡文号的条款不再重采驳回，排积压回扫随整份原件一起放行；无文号放行范围不变。
fill_code_docs 按 code_check 类别报对应原件份数。
#2269 N2（负责人 12-27“三条都同意”，Fable 诊断）：每个去向有出口和时限。
人工卡按原因设时限（MANUAL_DAYS，口径在审最老 ≤7 天），到期出口（DEADLINE_EXIT）：
  retry → 重排 Agent 一次（SRC 排积压回扫、非 SRC 排知识审核 Agent），重排后再到期仍是人工卡即驳回下线；
  reject → 驳回下线（依据或原件缺，可补原件、重采后重新提交）；
  escalate → 须人担责的不由程序判，标“超时”计数进审计并由看门狗发统筹群点名（文号与资质用语同时卡的仍留人工，也走这条）。
停滞看门狗（stall）报 ERROR 时触发处理：自动发布 / Agent 补全停滞即补排积压回扫并重排未在跑的知识审核 Agent；
部署机每小时 scripts/kb_disposition_check.sh 读最近一轮审计（kb-disposition-check），停滞、超时或 3 小时没跑一轮即发群。
#2299 N11（#2263-4，负责人 12-27“按建议”）：派包为 0（没有已下发、采集中或待核对的下发包）的期间，重采 REFETCH_DAYS
驳回暂停计时：去向状态记 refetch_tick（上一轮记点）与 refetch_paused（累计暂停天数），每轮派包为 0 即把记点以来的时长
记为暂停；存量重采状态没有记点的，派包为 0 时整段不计。
#2300 N12（负责人 12-27“按建议”，#2263 第 5 项）：人工卡（任何原因，含须人担责的）在审超过 MANUAL_MAX_DAYS 天无人处理
（起点为提交时间与最近一次人工审核动作中较晚者）按类别批量驳回下线——驳回不删除，可重采或补原件后重新提交；
审计只记按类别的条数（manual_expired_by）。须人担责的（HUMAN_REASONS）每天挑最老的 OWNER_DAILY 条推负责人
（owner_digest / kb-disposition-owner，kb_disposition_check.sh 每天一次），审计只记条数。
#2353（12-29 诊断拍板 2、4，负责人“同意！”）：抽检退回（candidate_result=returned）且没有人工意见、条目未下线的——
即 Agent 抽检已判不通过——不再进人工卡，直接驳回（RETURNED，sub 记未过的检查项），原因回流供给端：驳回意见写明
未过的检查项与 Agent 说明，来源说明里有白名单原网址的记一条缺口信号进下发包（采集机重采原件后重新入库），
审计按检查项计数（returned_by）。人工抽检退回的（有人工意见）仍是须人担责。
法规原文含测评、认证用语的卡点（boundary，资质边界）单列须人担责的 BOUNDARY：维持人工，不进 5 天到期驳回、
也不进 30 天批量驳回，到期只升级发群。须人担责的每条带责任人（owner：按专长派的知识专家 → 条目专家负责人；
都没有为空，推负责人时标“未派，负责人定”），owner_digest 报 unowned（没有责任人的条数）。
#2504（12-30“去等待：抽检退回自动驳回回流；无去向=0”，负责人“同意”）：知识审核 Agent 已审存疑（agent_flagged）的
不再停在人工卡等 3+3 天——按未过的程序规则与检查项定类别（sub），程序退回起草端（FLAG_RETURN，驳回意见写类别与
Agent 说明，有白名单原网址的记缺口信号重采）；资质边界类（boundary）留人工须人担责；两家冲突裁决、选优定主条目照旧
人工卡。每轮最多 FLAG_BATCH 条，同一轮记一个批次号（return_batch），undo_returns 可按批次撤回（撤回的留人工，不再退回）。
到期重排 Agent 带 retry（此前只排普通审核，run 判“已审过”直接跳过）。看门狗：在审超 AGED_DAYS 天未流出（aged）
按去向计数，较上一轮没下降即发群。
#2511：整批撤回（#2347 停止规则按批次撤回，candidate_result=rolled_back）的在审版本，依据原文补全已通过、没有人工意见的，
此前判“自动发布”却没有任何路径再发布（积压回扫只排没有补全记录的），两天后转停滞人工。现逐条复核回发布（REPUBLISH）：
Agent 抽检已通过的直接回候选；没抽过的 100% 重抽检（sample_state=pending）后回候选（依据层影子期，抽检出结论、
未暂停才晋级）；抽检不通过的按 #2353 驳回回流。候选影子期关闭时直接发布、照样 100% 抽检，自动发布暂停中则等恢复。
同一轮记一个批次号（republish_batch），undo_returns 按批次撤回（退回在审、记回 rolled_back，留人工不再回发布）；
运维命令 kb-disposition-republish 默认只计数。审计只记批次与条数。
#2630（#2609 平台侧 A）：模型不可用类（模型调用失败、Agent 未登记、演示模式）的临时卡点重排满、放回一次仍未过的，
不再驳回，也不因排了多天没进展转停滞人工卡（那条路到期会驳回）——去向记 MODEL_WAIT，模型不可用期间只等，
恢复后每 RETRY_HOURS 自动重排一次（SRC 标放回排积压回扫，非 SRC 排知识审核 Agent 重审）；超时驳回只留给内容问题
（返回格式解析不了等确定失败照旧驳回回流）。
#2630 B：补全前对整份来源（原件）跑一次机密级预检（source_fill.run），命中的按来源整批标记（precheck、src 记原件名称哈希），
去向按来源整批驳回（SOURCE_CONF），驳回意见写同一原件条数与类别，看门狗按原件合并成一条提示；审计只记类别、哈希与条数。
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..core import audit
from ..core.db import aware, utcnow
from ..models import AuditLog, Job, KbDispatchPack, KbItem, KbReview, KbReviewAssignment, KbVersion
from ..services import gateway, guard, jobs
from . import acquisition, agent_review, agent_sample, autopublish, candidate, conflict_rules, gap_pool, ingest_run, source_fill, sources, web_find
from . import review as rv

AUTO, AGENT, REFETCH, REJECT, MANUAL = "auto_publish", "agent_fill", "refetch", "reject", "manual"
KINDS = (AUTO, AGENT, REFETCH, REJECT, MANUAL)
LABELS = {AUTO: "自动发布（照常抽检）", AGENT: "Agent 补全", REFETCH: "重采", REJECT: "驳回", MANUAL: "人工卡"}
# #2242 人工卡原因（前三类须人担责，其余是 Agent 已做过、卡在例外上）
MANUAL_REASONS = {
    "human": "抽检退回、已有人工意见或条目已下线", "expert": "第三级或初审：须知识专家认可（公司经验认可）",
    "not_applicable": "不适用知识审核 Agent（非公开来源或须专家认可的类型）",
    "agent_flagged": "知识审核 Agent 已审存疑（例外）", "paused": "Agent 审核通过，自动发布暂停中",
    "retry_exhausted": "模型不可用类临时卡点重排满仍未过", "fill_stuck": "依据原文补全永久卡点",
    "no_ref": "依据为空且不适用 Agent", "no_source": "原件找不到且没有白名单原网址", "stale": "排 Agent 或自动发布后停滞升级",
    "boundary": "法规原文含测评、认证用语（资质边界，须人定，不到期驳回）",
}
BOUNDARY = "boundary"                     # #2353 拍板 4：资质用语卡点，维持人工、不进到期驳回
HUMAN_REASONS = ("human", "expert", "not_applicable", BOUNDARY)
RETURNED = "sample_returned"              # #2353 拍板 2：Agent 抽检不通过退回的直接驳回（sub 记未过的检查项）
FLAG_RETURN = "flag_return"                # #2504：Agent 已审存疑按类别程序退回起草端（sub 记类别）
FLAG_BATCH = 300                           # #2504：每轮最多退回条数（worker 每小时一轮）
UNDO_ACTION = "kb.disposition_undo"
REPUBLISH, REPUBLISH_WAIT = "rolled_back_republish", "rolled_back_wait"   # #2511 整批撤回逐条复核回发布
REPUBLISH_ACTION = "kb.disposition_republish"
AGED_DAYS = 7                              # #2504：在审超过这么多天仍未流出的计数（口径在审最老 ≤7 天）
EXPIRED = "manual_expired"                # #2300：人工卡超 30 天按类别批量驳回的原因键（sub 记原类别）
MANUAL_MAX_DAYS = 30                      # #2300：人工卡在审超过这么多天无人处理即批量驳回
OWNER_DAILY = 10                          # #2300：须人担责的每天推负责人条数
OWNER_ACTION = "kb.disposition_owner"
OWNER_HOURS = 26                          # #2598：须人担责有条目、这么多小时没推负责人即告警（每天一推，留 2 小时余量）
CODE = "code_stuck"                       # #2270：文号永久卡点去重采 / 驳回的原因键（不算人工卡）
AGENT_RETRY = source_fill.FILL_RETRY      # Agent 审核没判成 / 暂停转人工的最多重排次数
RETRY_HOURS = 6                           # 两次重排至少间隔（worker 每小时跑一轮）

# 原件找不到（拍板 3：自动发采集机重采一次，再失败下线）
# #2268 N1：积压回扫跳过记录里原件类原因（解析失败、sha256 不一致）同样重采；其余跳过原因（白名单外、漏切、
# 清单不是现行、切出的条款对不上、核对出错）走人工卡 fill_stuck，卡点键写在 sub
REFETCH_STUCK = ("no_file", "missing", "no_manifest", "parse", "sha256")
REVIEWER, ROLE = "platform:disposition", "disposition"   # 去向状态记录（platform 前缀算自动，不算人工动过）
ACTION = "kb.disposition"
STALE_DAYS = 2           # Agent 补全 / 自动发布停这么多天没进展即升级（积压回扫每日一轮，留两轮）
REFETCH_DAYS = 7         # 发采集机重采后这么多天仍找不到原件：再失败，驳回下线（拍板 3）
# #2269：人工卡各原因的时限（天）与到期出口；能重排 Agent 的留两轮各 3 天，其余 5 天，合计不超过在审 7 天口径
MANUAL_DAYS = {"human": 5, "expert": 5, "not_applicable": 5, "agent_flagged": 3, "paused": 3,
               "retry_exhausted": 3, "stale": 3, "fill_stuck": 5, "no_ref": 5, "no_source": 5, BOUNDARY: 5}
DEADLINE_EXIT = {"human": "escalate", "expert": "escalate", "not_applicable": "escalate", "paused": "escalate",
                 "agent_flagged": "retry", "retry_exhausted": "retry", "stale": "retry",
                 "fill_stuck": "reject", "no_ref": "reject", "no_source": "reject", BOUNDARY: "escalate"}
# #2362（12-29 拍板 2，自动化优先）：人工卡 retry_exhausted / no_source 自动消化，不留在人工队列。
# 原件找不到又没有白名单原网址的直接驳回下线并回流采集（缺口池记一条，按依据文件名）；清单比对口径升级前记的
# “清单里找不到”先排回扫按新口径（规范化名称、网址、标准号、sha256）重比。重排满仍未过的：可重试的（模型调用失败、
# 超时、Agent 未登记或演示模式、#2343 修复之前卡住的）放回一次，放回后仍未过或确定失败（格式解析不了等）驳回回流。
NO_SOURCE, RETRY_FAILED = "no_source", "retry_failed"
# #2498：原件找不到（NO_SOURCE）和重采超期（REFETCH_EXPIRED）的先联网搜官方原文网址一次，找到即转重采（WEB_FOUND）
REFETCH_EXPIRED, WEB_FOUND = "refetch_expired", "web_found"
EXHAUSTED_RETRY, EXHAUSTED_WAIT, REMATCH = "exhausted_retry", "exhausted_wait", "rematch"
MODEL_WAIT = "model_wait"           # #2630：模型不可用类重排满仍未过，等模型恢复后自动重排（不驳回）
SOURCE_CONF = "source_confidential"   # #2630 B：补全前整份来源机密级预检命中，按来源整批驳回（sub 记原件名称哈希）
DRAIN = (NO_SOURCE, RETRY_FAILED, EXHAUSTED_RETRY, REMATCH, MODEL_WAIT)
RETRYABLE_NOTES = ("模型调用失败", "知识审核 Agent 未登记、已停用或 md 缺失", "未接入模型（演示模式）", "自动发布已暂停")
MODEL_NOTES = RETRYABLE_NOTES[:3]   # #2630：模型不可用类（不含自动发布暂停）
FIX_AT = "2026-12-28T12:16:00"     # #2343 超时卡死自愈合并（UTC）；没记时间或早于此的卡点按可重试
_URL = re.compile(r"https?://[^\s，。；、）)]+")
log = logging.getLogger(__name__)


@dataclasses.dataclass(frozen=True)
class Disposition:
    kind: str
    why: str                     # 人工卡上写：Agent 已做什么、卡在哪；不含原文
    reason: str = ""             # #2242：人工卡原因（MANUAL_REASONS 键）；Agent 重排为 agent_retry
    sub: str = ""                # 补全永久卡点的卡点键（“+”连接），只用于计数
    free: bool = False           # #2259：暂停解除后的重排，不计 agent_retry 次数、不触发重排用尽
    overdue: bool = False        # #2269：人工卡已超时限、须人担责，看门狗发群升级
    doc: str = ""                # #2298：文号卡点所属原件名称，只用于按原件计份数（不进审计）
    model: bool = False          # #2630：模型不可用类临时卡点（不因停滞转人工、不驳回）


def _fill(rows: list[dict | None]) -> dict:
    """最近一条补全记录的 source_fill 段（没有为空）。"""
    for f in reversed(rows):
        sf = (f or {}).get("source_fill")
        if sf:
            return dict(sf)
    return {}


def _url(v: KbVersion) -> str:
    """来源说明里白名单内的原网址（重采用）；没有返回空串。"""
    m = _URL.search(v.source_detail or "")
    return m.group(0) if m and sources.is_official(m.group(0)) else ""


def _age(st: dict, key: str, now: datetime) -> float:
    try:
        return (now - datetime.fromisoformat(str(st[key]))).total_seconds() / 86400
    except (KeyError, ValueError, TypeError):
        return 0.0


def dispatch_idle(db: Session) -> bool:
    """#2299：派包为 0——没有已下发、采集中或已回传待核对的下发包（重采计时暂停）。"""
    return db.scalar(select(KbDispatchPack.id).where(KbDispatchPack.status.in_(gap_pool.PACK_OPEN)).limit(1)) is None


def _refetch_paused(st: dict, now: datetime, idle: bool) -> float:
    """#2299：重采计时累计暂停天数（含本轮派包为 0 时上次记点以来的时长；没有记点的存量状态整段计）。"""
    p = float(st.get("refetch_paused") or 0)
    if idle:
        p += _age(st, "refetch_tick" if st.get("refetch_tick") else "refetch_at", now)
    return p


def classify(v: KbVersion, fill_rows: list[dict | None], reviewers: Iterable[str], st: dict | None = None,
             now: datetime | None = None, agent_rows: list[dict | None] | None = None,
             paused: str = "", settled: set[tuple[str, str]] | None = None,
             human_at: datetime | None = None, dispatch_idle: bool = False,
             sample: dict | None = None) -> Disposition:
    """一个在审版本的去向。fill_rows：该版本 agent_fill 记录的 findings（按 id 升序）；reviewers：全部审核人；
    st：上一轮去向状态（kind、since、refetch_at、agent_retry），用于停滞升级、重采二次失败与 Agent 重排次数；
    agent_rows：知识审核 Agent 记录的 findings（按 id 升序）；paused：当前 Agent 自动发布暂停原因（空串为没暂停）；
    settled：文号已核定的原件（名称、sha256，source_fill.settled_docs）；
    human_at：最近一次人工审核动作时间（#2300 无人处理 30 天的计时从它与提交时间中较晚者起）；
    dispatch_idle：本轮派包为 0（#2299，重采计时暂停）；sample：Agent 抽检记录的 findings（#2353 驳回原因回流）。"""
    st, now = st or {}, now or utcnow()
    if (v.candidate_result == "returned" and not v.item.retired
            and all(r.startswith(autopublish.AUTO_REVIEWERS) for r in reviewers)
            and not guard.check("\n".join((v.title or "", v.summary or "", v.body or ""))).blocked):
        return returned(sample)
    if v.candidate_result == autopublish.ROLLED_BACK and not v.item.retired:      # #2511 整批撤回
        d = _rolled_back(v, fill_rows, reviewers, st, paused, sample)
        if d is not None:
            return d
    if settled and source_fill.released(v.ref_document, {"source_fill": _fill(fill_rows)}, settled) and not any(
            not r.startswith(autopublish.AUTO_REVIEWERS) for r in reviewers):
        return Disposition(AGENT, "只卡文号，同一原件文号已核定，排积压回扫随整份条款一起放行（#2298）")
    d = _classify(v, fill_rows, reviewers, st, now, agent_rows or [], paused, dispatch_idle)
    if d.reason == CODE:
        d = dataclasses.replace(d, doc=v.ref_document or "")
    if d.kind != MANUAL:
        return d
    if d.reason != BOUNDARY and idle_days(v, human_at, now) > MANUAL_MAX_DAYS:
        label = MANUAL_REASONS.get(d.reason, d.reason)
        return Disposition(REJECT, f"人工卡（{label}）在审超过 {MANUAL_MAX_DAYS} 天无人处理，按类别批量驳回下线"
                           "（不删除，可重采或补原件后重新提交；#2300）", EXPIRED, d.reason)
    return _deadline(d, st, now)


def returned(sample: dict | None) -> Disposition:
    """#2353：Agent 抽检不通过退回的版本直接驳回；理由写未过的检查项与 Agent 说明（回流供给端），sub 记检查项键。"""
    f = sample or {}
    checks = f.get("checks") if isinstance(f.get("checks"), dict) else {}
    bad = sorted(k for k, c in checks.items() if isinstance(c, dict) and c.get("pass") is not True)
    what = "、".join(agent_sample.CHECKS.get(k, k) for k in bad) or "未记检查项"
    note = str(f.get("problem") or f.get("note") or "").strip()[:300]
    return Disposition(REJECT, f"Agent 抽检不通过退回（未过：{what}）" + (f"：{note}" if note else "")
                       + "；按 #2353 直接驳回，原因回流供给端（有白名单原网址的发采集机重采后重新入库）",
                       RETURNED, "+".join(bad) or "unknown")


def _rolled_back(v: KbVersion, fill_rows: list[dict | None], reviewers: Iterable[str], st: dict, paused: str,
                 sample: dict | None) -> Disposition | None:
    """#2511：整批撤回、依据原文补全已通过、没有人工意见的去向；不符合的返回 None 走常规判断。"""
    if any(not r.startswith(autopublish.AUTO_REVIEWERS) for r in reviewers):
        return None
    if guard.check("\n".join((v.title or "", v.summary or "", v.body or ""))).blocked:
        return None
    if st.get("undone"):
        return Disposition(MANUAL, "整批撤回后回发布已按批次撤销，留人工定（#2511）", "human")
    if v.sample_state == "failed":
        return returned(sample)
    sf = _fill(fill_rows)
    if not sf or sf.get("stuck"):
        return None
    passed = v.sample_state == "passed"
    sub = "passed" if passed else "resample"
    how = "Agent 抽检已通过，直接回候选" if passed else "未抽检，100% 重抽检后回候选（依据层影子期）"
    if paused and not candidate.enabled():
        return Disposition(AUTO, f"整批撤回（#2347）后依据原文补全已通过；自动发布暂停中（{paused}），恢复后逐条复核回发布",
                           REPUBLISH_WAIT, sub)
    return Disposition(AUTO, f"整批撤回（#2347）后依据原文补全已通过，逐条复核回发布：{how}（#2511）", REPUBLISH, sub)


def idle_days(v: KbVersion, human_at: datetime | None, now: datetime) -> float:
    """#2300：无人处理天数，起点为提交时间（没有取创建时间）与最近一次人工审核动作中较晚者；都没有为 0。"""
    start = [aware(t) for t in (v.submitted_at or v.created_at, human_at) if t is not None]
    return (now - max(start)).total_seconds() / 86400 if start else 0.0


def _deadline(d: Disposition, st: dict, now: datetime) -> Disposition:
    """#2269：人工卡停留超过该原因时限的出口（见模块说明）；没到期原样返回。"""
    days = MANUAL_DAYS.get(d.reason, 3)
    if st.get("kind") != MANUAL or _age(st, "since", now) <= days:
        return d
    label = MANUAL_REASONS.get(d.reason, d.reason)
    exit_ = DEADLINE_EXIT.get(d.reason, "retry")
    if exit_ == "escalate":                     # 须人担责（含资质用语卡点 BOUNDARY，#2353）：只升级，不驳回
        return dataclasses.replace(d, why=f"{d.why}（人工卡超过 {days} 天时限，已发群升级）", overdue=True)
    if exit_ == "retry" and not st.get("deadline_retry"):
        return Disposition(AGENT, f"人工卡（{label}）超过 {days} 天无人处理，到期重排 Agent 一次", "deadline_retry")
    tail = "到期重排 Agent 后仍未过" if exit_ == "retry" else "依据或原件缺"
    return Disposition(REJECT, f"人工卡（{label}）超过 {days} 天时限，{tail}，驳回下线（可补原件或重采后重新提交）")


def _classify(v: KbVersion, fill_rows: list[dict | None], reviewers: Iterable[str], st: dict, now: datetime,
              agent_rows: list[dict | None], paused: str, idle: bool = False) -> Disposition:
    d = _base(v, fill_rows, reviewers, st, agent_rows, paused, now)
    if d.kind in (REJECT, MANUAL):
        return d
    if (st.get("refetch_at") and d.kind in (AGENT, REFETCH)
            and _age(st, "refetch_at", now) - _refetch_paused(st, now, idle) > REFETCH_DAYS):
        return Disposition(REJECT, f"已发采集机重采 {REFETCH_DAYS} 天（派包为 0 期间不计）仍找不到原件，驳回下线（拍板 3）",
                           *((CODE, d.sub) if d.reason == CODE else (REFETCH_EXPIRED,)))
    if d.kind == REFETCH:
        if st.get("refetch_at"):
            return d
        if _url(v):
            return d
        if d.reason == CODE:
            return Disposition(REJECT, "文号永久卡点且来源说明里没有白名单内的原网址可重采，驳回下线（#2270）", CODE, d.sub)
        return Disposition(REJECT, "原件找不到，来源说明里没有白名单内的原网址可重采，驳回下线并回流采集"
                           "（不删除，补原件后可重新提交；#2362）", NO_SOURCE)
    if st.get("kind") == d.kind and _age(st, "since", now) > STALE_DAYS:
        if d.model:                              # #2630：模型不可用类不转停滞人工卡，等模型恢复后自动重排
            return d if d.reason in ("agent_retry", MODEL_WAIT) else _model_wait(d.why)
        if d.kind == AGENT and v.item.doc_type == "SRC" and not st.get("refetch_at") and _url(v):
            return Disposition(REFETCH, f"排补全 {STALE_DAYS} 天仍没找到原件（清单或文件缺），发采集机重采一次")
        return Disposition(MANUAL, f"{LABELS[d.kind]}排了 {STALE_DAYS} 天没有进展（{d.why}），请人看", "stale")
    return d


def _exhausted(st: dict, now: datetime, notes: list[str], at: str, what: str, final: bool = True) -> Disposition:
    """#2362：重排满仍未过的出口——可重试的放回一次；放回后仍未过或确定失败的驳回回流。
    final=False（只因自动发布暂停卡住）不驳回，放回后仍未过留人工。"""
    if st.get(EXHAUSTED_RETRY):
        if _age(st, "retry_at", now) * 24 < RETRY_HOURS:
            return Disposition(AGENT, f"{what}；已放回重试一次，等结果（#2362）", EXHAUSTED_WAIT,
                               model=final and _model_class(notes))
        if not final:
            return Disposition(MANUAL, f"{what}；放回重试一次仍未过，请人看", "retry_exhausted")
        if _model_class(notes):
            return _model_wait(f"{what}；放回重试一次仍未过")
        return Disposition(REJECT, f"{what}；放回重试一次仍未过，驳回下线并回流采集（不删除，可重新提交；#2362）",
                           RETRY_FAILED)
    if any(n in x for x in notes for n in RETRYABLE_NOTES) or not at or at < FIX_AT:
        return Disposition(AGENT, f"{what}；属可重试（模型调用失败、超时或 #2343 修复前卡住），放回一次（#2362）",
                           EXHAUSTED_RETRY, model=final and _model_class(notes))
    if not final:
        return Disposition(MANUAL, f"{what}，请人看", "retry_exhausted")
    return Disposition(REJECT, f"{what}；确定失败（非模型不可用类），驳回下线并回流采集（不删除，可重新提交；#2362）",
                       RETRY_FAILED)


def _model_class(notes: list[str]) -> bool:
    return any(n in x for x in notes for n in MODEL_NOTES)


def _model_wait(what: str) -> Disposition:
    return Disposition(AGENT, f"{what}；属模型不可用类，不驳回，模型恢复后自动重排（#2630）", MODEL_WAIT, model=True)


def _agent_after_review(v: KbVersion, st: dict, agent_rows: list[dict | None], paused: str,
                        now: datetime | None = None) -> Disposition:
    """非 SRC、知识审核 Agent 已审过：只出意见的归专家认可；没判成或只因暂停转人工的重排 Agent；Agent 判存疑的留人工。"""
    if agent_review.advisory(v):
        return Disposition(MANUAL, "知识审核 Agent 已出意见；第三级或初审须一位知识专家认可", "expert")
    f = dict(next((r for r in reversed(agent_rows) if r), None) or {})
    due = agent_review.retry_due(f)
    now = now or utcnow()
    n = int(st.get("agent_retry") or 0)
    if due == "paused" and paused:
        return Disposition(MANUAL, f"知识审核 Agent 已审通过，自动发布暂停中（{paused}），恢复后重排", "paused")
    if due == "paused":
        return Disposition(AGENT, "知识审核 Agent 上次审过但因自动发布暂停转人工，暂停已解除，重排审核（不计重排次数）",
                           "agent_retry", free=True)
    if due:
        what = "上次没判成（模型不可用、出错或返回解析不了）" if due == "failed" else "上次审过但因自动发布暂停转人工"
        if n < AGENT_RETRY:
            return Disposition(AGENT, f"知识审核 Agent {what}，重排审核（第 {n + 1} 次）", "agent_retry",
                               model=due == "failed")
        return _exhausted(st, now, [str(f.get("note") or "")], str(f.get("at") or ""),
                          f"知识审核 Agent {what}，已重排 {AGENT_RETRY} 次仍未过")
    rules = "、".join(agent_review.RULES.get(k, k) for k in (f.get("rules_failed") or []))
    manual = Disposition(MANUAL, "知识审核 Agent 已审：存疑" + (f"，程序规则未过：{rules}" if rules else "")
                         + f"，问题 {len(f.get('issues') or [])} 条，请人看标出的问题", "agent_flagged")
    dual = f.get("dual") if isinstance(f.get("dual"), dict) else {}
    if st.get("undone") or dual.get("conflict") or f.get("precedence"):     # 撤回的、两家冲突裁决、选优定主条目留人
        return manual
    cats = flag_categories(f)
    if "boundary" in cats:
        return Disposition(MANUAL, manual.why + "（含资质边界用语，须人定）", BOUNDARY, "+".join(cats))
    what = "、".join(FLAG_LABELS.get(k, k) for k in cats)
    note = "；".join(str(i.get("problem") or "") for i in (f.get("issues") or [])[:3] if isinstance(i, dict))[:300]
    return Disposition(REJECT, f"知识审核 Agent 已审存疑（未过：{what}）" + (f"：{note}" if note else "")
                       + "；按 #2504 程序退回起草端，改后重新提交（不删除）", FLAG_RETURN, "+".join(cats))


FLAG_LABELS = {**agent_review.CHECKS, **agent_review.RULES, "verdict": "收录判定未通过", "unknown": "未记类别"}


def flag_categories(f: dict) -> list[str]:
    """#2504：Agent 存疑的原因类别——没过的程序规则、没过的检查项、收录判定不是“收录”，去重排序；都没有为 unknown。"""
    cats = set(map(str, f.get("rules_failed") or []))
    checks = f.get("checks") if isinstance(f.get("checks"), dict) else {}
    cats |= {k for k, c in checks.items() if isinstance(c, dict) and c.get("pass") is not True}
    if (f.get("verdict") or {}).get("verdict", "include") != "include":
        cats.add("verdict")
    return sorted(cats) or ["unknown"]


def _base(v: KbVersion, fill_rows: list[dict | None], reviewers: Iterable[str], st: dict | None = None,
          agent_rows: list[dict | None] | None = None, paused: str = "", now: datetime | None = None) -> Disposition:
    g = guard.check("\n".join((v.title or "", v.summary or "", v.body or "")))
    if g.blocked:
        return Disposition(REJECT, "现行机密级检测仍命中（两档都不收，拍板 2）")
    human = any(not r.startswith(autopublish.AUTO_REVIEWERS) for r in reviewers)
    if v.candidate_result == "returned" or v.item.retired or human:     # Agent 抽检退回的已在 classify 驳回（#2353）
        return Disposition(MANUAL, "人工抽检退回、已有人工意见或条目已下线，留人工定", "human")
    sf = _fill(fill_rows)
    stuck = list(sf.get("stuck") or [])
    if not sf:
        if v.item.doc_type == "SRC":
            return Disposition(AGENT, "还没有补全记录，排 Agent 依据原文补全")
        no_ref = not (v.ref_document or "").strip()
        fits = agent_review.eligible(v) or agent_review.advisory(v)
        if fits and not any(r == agent_review.REVIEWER for r in reviewers):
            return Disposition(AGENT, "排知识审核 Agent 审核" + ("（依据为空，审核里先由 Agent 补依据，#2055）" if no_ref else ""))
        if fits:
            return _agent_after_review(v, st or {}, agent_rows or [], paused, now)
        if no_ref:
            return Disposition(MANUAL, "依据为空（#2055），且不适用知识审核 Agent，请人补依据或驳回", "no_ref")
        return Disposition(MANUAL, "不适用知识审核 Agent（非公开来源或须专家认可的类型），等知识专家审核", "not_applicable")
    if not stuck:
        return Disposition(AUTO, "依据原文核验已全过，照常抽检发布")
    done = "；".join(str(x) for x in (sf.get("done") or [])) or "补全未完成"
    where = "、".join(source_fill.STUCK.get(k, k) for k in stuck)
    if stuck == ["no_manifest"] and sf.get("skip") and int(sf.get("match") or 0) < source_fill.MATCH_V:
        return Disposition(AGENT, "清单比对口径已更新，排积压回扫按规范化名称、网址、标准号、sha256 重新比对（#2362）",
                           REMATCH)
    if any(k in REFETCH_STUCK for k in stuck):
        return Disposition(REFETCH, f"原件找不到（{where}），发采集机重采一次，再失败下线")
    if source_fill.temporary({"source_fill": sf}):
        if source_fill._attempt({"source_fill": sf}) <= source_fill.FILL_RETRY:
            return Disposition(AGENT, f"临时卡点（{where}），恢复后重排补全", model=stuck != ["paused"])
        st, now = st or {}, now or utcnow()
        waited = st.get(EXHAUSTED_RETRY) and _age(st, "retry_at", now) * 24 >= RETRY_HOURS
        if source_fill._requeued({"source_fill": sf}) and not waited:   # #2374：回扫不重扫的过时限走驳回
            return Disposition(AGENT, "重排满后已放回补全一次，等积压回扫（#2362）", EXHAUSTED_WAIT,
                               model=stuck != ["paused"])
        return _exhausted(st, now, [str(x) for x in sf.get("done") or []], str(sf.get("at") or ""),
                          f"Agent 已做：{done}；临时卡点重排 {source_fill.FILL_RETRY} 次仍卡在：{where}",
                          final=stuck != ["paused"])
    if "confidential" in stuck and sf.get("guard") and sf.get("precheck"):
        cats = "、".join(sorted(map(str, sf["guard"])))
        return Disposition(REJECT, f"补全前整份来源机密级预检命中（类别：{cats}），同一原件 {int(sf.get('batch') or 1)} 条"
                           "整批驳回，两档都不收（拍板 2；#2630）", SOURCE_CONF, str(sf.get("src") or "unknown"))
    if "confidential" in stuck and sf.get("guard"):
        return Disposition(REJECT, "补全时原件经现行机密级检测命中（已记类别），两档都不收（拍板 2）")
    if "confidential" in stuck:
        return Disposition(AGENT, "补全时机密级卡点，现行检测未命中，放回补全（拍板 2）")
    if "code" in stuck and source_fill._stale_code({"source_fill": sf}):
        return Disposition(AGENT, "旧口径文号卡点，按 B87 无文号口径重排补全")
    if "code" in stuck and "boundary" not in stuck:
        cc = str(sf.get("code_check") or "") or "unknown"
        return Disposition(REFETCH, f"Agent 已做：{done}；文号永久卡点（{source_fill.CODE_CHECKS.get(cc, cc)}），"
                           "原文没有可核的文号又不合无文号参考口径，发采集机重采一次，再不过驳回（#2270）", CODE, f"code:{cc}")
    sub = "+".join(sorted(map(str, stuck)))
    if "boundary" in stuck:                     # #2353 拍板 4：资质用语卡点维持人工，须人担责，不到期驳回
        return Disposition(MANUAL, f"Agent 已做：{done}；卡在：{where}（法规原文含测评、认证用语，资质边界须人定）",
                           BOUNDARY, sub)
    return Disposition(MANUAL, f"Agent 已做：{done}；卡在：{where}", "fill_stuck", sub)


def _whitelist(db: Session) -> tuple[str, ...]:
    return gap_pool.whitelist(db)


def disposition_all(db: Session, now: datetime | None = None,
                    human: dict[int, datetime] | None = None) -> dict[int, Disposition]:
    """全部在审版本 → 去向（批量查补全记录、审核人与去向状态，不逐条查库；白名单整轮只读一次）。
    human：传入空字典时填回各版本最近一次人工审核动作时间（owner_digest 复用）。"""
    human = {} if human is None else human
    fills: dict[int, list[dict | None]] = defaultdict(list)
    agents: dict[int, list[dict | None]] = defaultdict(list)
    who: dict[int, list[str]] = defaultdict(list)
    states: dict[int, dict] = {}
    samples: dict[int, dict] = {}
    for vid, role, reviewer, f, at in db.execute(
            select(KbReview.version_id, KbReview.review_role, KbReview.reviewer, KbReview.findings,
                   KbReview.created_at)
            .join(KbVersion, KbVersion.id == KbReview.version_id)
            .where(KbVersion.status == "in_review").order_by(KbReview.id)):
        who[vid].append(reviewer or "")
        if at is not None and not (reviewer or "").startswith(autopublish.AUTO_REVIEWERS):
            human[vid] = max(human.get(vid, aware(at)), aware(at))
        if role == source_fill.ROLE:
            fills[vid].append(f)
        elif role == agent_review.ROLE and reviewer == agent_review.REVIEWER:
            agents[vid].append(f)
        elif role == ROLE and reviewer == REVIEWER:
            states[vid] = dict((f or {}).get("disposition") or {})
        elif role == agent_sample.ROLE and reviewer == agent_sample.REVIEWER:
            samples[vid] = dict(f or {})
    out: dict[int, Disposition] = {}
    now = now or utcnow()
    paused = autopublish.suspended(db, agent_review.KIND)
    idle = dispatch_idle(db)
    settled = (source_fill.settled_docs(db)
               if any(source_fill.code_only({"source_fill": _fill(r)}) for r in fills.values()) else set())
    with sources.official_whitelist(_whitelist(db)):
        for v in db.scalars(select(KbVersion).options(selectinload(KbVersion.item))
                            .where(KbVersion.status == "in_review").order_by(KbVersion.id)):
            out[v.id] = classify(v, fills.get(v.id, []), who.get(v.id, []), states.get(v.id), now,
                                 agents.get(v.id, []), paused, settled, human.get(v.id), idle, samples.get(v.id))
    return out


def _reasons(got: Iterable[Disposition]) -> dict[str, int | dict[str, int]]:
    """#2270：fill_code_by 文号永久卡点（重采 / 驳回）按 code_check 类别计数。
    #2242：人工卡按原因计数（各原因之和 == 人工卡条数）、须人担责条数、补全永久卡点按卡点键计数。"""
    by = {k: 0 for k in MANUAL_REASONS}
    stuck: dict[str, int] = defaultdict(int)
    code: dict[str, int] = defaultdict(int)
    docs: dict[str, set[str]] = defaultdict(set)
    expired: dict[str, int] = defaultdict(int)
    drain: dict[str, int] = {k: 0 for k in DRAIN}
    back: dict[str, int] = defaultdict(int)
    flag: dict[str, int] = defaultdict(int)
    conf: dict[str, int] = defaultdict(int)
    got = list(got)
    for d in got:
        if d.kind != MANUAL and d.reason in drain:
            drain[d.reason] += 1
        if d.reason == RETURNED:
            for k in d.sub.split("+"):
                back[k] += 1
        if d.reason == FLAG_RETURN:
            for k in d.sub.split("+"):
                flag[k] += 1
        if d.reason == SOURCE_CONF:
            conf[d.sub] += 1
        if d.reason == EXPIRED:
            expired[d.sub] += 1
        if d.reason == CODE:
            code[d.sub.removeprefix("code:")] += 1
            docs[d.sub.removeprefix("code:")].add(d.doc)
        if d.kind == MANUAL:
            by[d.reason if d.reason in by else "agent_flagged"] += 1
            if d.sub:
                stuck[d.sub] += 1
    return {"manual_by_reason": by, "human_required": sum(by[k] for k in HUMAN_REASONS), "fill_stuck_by": dict(stuck),
            "fill_code_by": dict(code), "fill_code_docs": {k: len(v) for k, v in docs.items()},
            "manual_expired_by": dict(expired), "auto_drain_by": drain, "returned_by": dict(back),
            "flag_return_by": dict(flag), "confidential_by_source": dict(conf), "manual_overdue": sum(1 for d in got if d.kind == MANUAL and d.overdue)}


def summary(db: Session) -> dict[str, int | dict[str, int]]:
    """按去向报条数；none 恒为 0（不变式），total 为在审总数。"""
    got = disposition_all(db)
    counts = {k: 0 for k in KINDS}
    for d in got.values():
        counts[d.kind] += 1
    total = int(db.scalar(select(func.count()).select_from(KbVersion).where(KbVersion.status == "in_review")) or 0)
    return {"total": total, "none": total - sum(counts.values()), "by_kind": counts,
            "agent_no_record": _agent_no_record(db, got), **_reasons(got.values()), **_aged(db, got)}


def _aged(db: Session, got: dict[int, Disposition], now: datetime | None = None) -> dict:
    """#2504 看门狗：在审超 AGED_DAYS 天（自提交起，没有取创建时间）、本轮不驳回的版本条数与按去向分布。"""
    now = now or utcnow()
    by = {k: 0 for k in KINDS}
    for vid, sub, cre in db.execute(select(KbVersion.id, KbVersion.submitted_at, KbVersion.created_at)
                                    .where(KbVersion.id.in_(list(got)))) if got else ():
        t = sub or cre
        d = got[vid]
        if t is not None and d.kind != REJECT and (now - aware(t)).total_seconds() > AGED_DAYS * 86400:
            by[d.kind] += 1
    return {"aged": sum(by.values()), "aged_by_kind": by}


def _agent_no_record(db: Session, got: dict[int, Disposition]) -> int:
    """#2268 口径：去向为 Agent 补全、却没有任何 agent_fill 记录的 SRC 在审版本条数（回扫跑过一轮后应为 0；
    非 0 表示回扫没覆盖到，如下载目录没配或回扫还没跑到）。"""
    has = set(db.scalars(select(KbReview.version_id).where(KbReview.review_role == source_fill.ROLE)))
    src = set(db.scalars(select(KbVersion.id).join(KbItem, KbItem.id == KbVersion.item_id)
                         .where(KbVersion.status == "in_review", KbItem.doc_type == "SRC")))
    return sum(1 for vid, d in got.items() if d.kind == AGENT and vid in src and vid not in has)


# ---- P1：按去向执行（worker 每小时 _kb_disposition） ----

def _state_row(db: Session, vid: int) -> KbReview | None:
    return db.scalar(select(KbReview).where(KbReview.version_id == vid, KbReview.reviewer == REVIEWER,
                                            KbReview.review_role == ROLE))


def state(db: Session, vid: int) -> dict:
    r = _state_row(db, vid)
    return dict(((r.findings if r else None) or {}).get("disposition") or {})


def _reject(db: Session, v: KbVersion, why: str) -> None:
    """平台驳回（同 autopublish._recollect 口径：reviewer=role=platform 一条记录）。"""
    r = db.scalar(select(KbReview).where(KbReview.version_id == v.id, KbReview.reviewer == autopublish.PLATFORM,
                                         KbReview.review_role == autopublish.PLATFORM))
    if r is None:
        r = KbReview(version_id=v.id, reviewer=autopublish.PLATFORM, review_role=autopublish.PLATFORM)
        db.add(r)
    r.decision, r.comment, v.status = "reject", why[:1000], "rejected"


def _requeue_fill(db: Session, vid: int) -> bool:
    """#2362：SRC 重排满的补全记录标“放回”，积压回扫照扫（下一次补全覆盖记录后去掉标记）。"""
    r = db.scalar(select(KbReview).where(KbReview.version_id == vid, KbReview.reviewer == source_fill.REVIEWER,
                                         KbReview.review_role == source_fill.ROLE))
    if r is None:
        return False
    f = dict(r.findings or {})
    r.findings = {**f, "source_fill": {**(f.get("source_fill") or {}), "requeue": True}}
    return True


def _pending_agent_reviews(db: Session) -> set[int]:
    out: set[int] = set()
    for p in db.scalars(select(Job.payload).where(Job.kind == "kb.agent_review",
                                                  Job.status.in_((jobs.QUEUED, jobs.RUNNING)))):
        try:
            out.add(int(json.loads(p or "{}").get("version_id") or 0))
        except (ValueError, TypeError, AttributeError):
            continue
    return out


# #2243：这几类审核记录的“驳回”一律伴随版本退回；抽检（sample / recheck）不通过退回人工是正常在审，不在此列
REJECT_ROLES = (autopublish.PLATFORM, agent_review.ROLE, "content", "compliance")
RECONCILE = "kb.reject_reconcile"


def reconcile_rejected(db: Session, actor: str, apply: bool = False) -> dict:
    """已有驳回记录（平台去向、审核 Agent 先判、人工退回）、状态却仍为 in_review 的版本改为 rejected。
    apply=False 只列出；审计只记条数与版本编号。"""
    vids = sorted(set(db.scalars(select(KbReview.version_id).join(KbVersion, KbVersion.id == KbReview.version_id)
                                 .where(KbVersion.status == "in_review", KbReview.decision == "reject",
                                        KbReview.review_role.in_(REJECT_ROLES)))))
    if apply and vids:
        for v in db.scalars(select(KbVersion).where(KbVersion.id.in_(vids))):
            v.status = "rejected"
        db.commit()
        audit.record(db, actor=actor, action=RECONCILE, result="allowed", fixed=len(vids), versions=vids[:200])
    return {"total": len(vids), "versions": vids, "applied": bool(apply and vids)}


def execute(db: Session, actor: str = autopublish.PLATFORM, now: datetime | None = None) -> dict:
    """全部在审版本定去向并执行；每个版本只在去向变化时动作一次。返回 summary 同口径计数 + acted（本轮动作数）。"""
    now = now or utcnow()
    reconcile_rejected(db, actor, apply=True)       # #2243：存量驳回未落状态的先修正，再定去向
    got = disposition_all(db, now)
    vs = {v.id: v for v in db.scalars(select(KbVersion).options(selectinload(KbVersion.item))
                                      .where(KbVersion.id.in_(list(got))))} if got else {}
    acted = {k: 0 for k in KINDS}
    counts = {k: 0 for k in KINDS}
    need_backfill = need_recheck = False
    busy = _pending_agent_reviews(db)
    idle = dispatch_idle(db)
    signals: list[acquisition.Signal] = []
    batch, returned_n = f"flag-{now:%Y%m%d%H%M}", 0
    web_on, web_asked, web_found = web_find.enabled(), 0, 0
    wl = _whitelist(db) if web_on else ()
    rbatch = f"republish-{now:%Y%m%d%H%M}"
    model_down = gateway.unavailable(probe=False) or jobs.outage_waiting(db)    # #2630：模型不可用期间只等不重排
    for vid, d in list(got.items()):
        v = vs[vid]
        r = _state_row(db, vid)
        old = dict(((r.findings if r else None) or {}).get("disposition") or {})
        web_url, tried = "", False
        if (web_on and d.reason in (NO_SOURCE, REFETCH_EXPIRED) and not old.get("web_tried")
                and web_asked < web_find.BATCH):
            web_asked, tried = web_asked + 1, True   # #2498：驳回前先联网搜一次官方原文网址（每版本一次），找到即转重采
            with sources.official_whitelist(wl):
                web_url = web_find.find_official(db, v.ref_document or "", v.ref_code or "", actor=actor, whitelist=wl)
            if web_url and web_url != _url(v) and web_url != old.get("web_url"):
                web_found += 1
                d = got[vid] = Disposition(REFETCH, "原件找不到，联网搜索找到官方原文网址，发采集机重采一次，"
                                           "再失败按 12-25 拍板下线（#2498）", WEB_FOUND)
            else:
                web_url = ""
        if d.reason == FLAG_RETURN:
            if returned_n >= FLAG_BATCH:                 # #2504：每轮有上限，超出的下一轮退回
                d = got[vid] = Disposition(MANUAL, f"{d.why}（本轮退回已满 {FLAG_BATCH} 条，下一轮退回）", "agent_flagged")
            else:
                returned_n += 1
        counts[d.kind] += 1
        changed = old.get("kind") != d.kind or bool(web_url)
        if changed and d.kind in (AGENT, AUTO) and v.item.doc_type == "SRC":
            need_backfill = True                       # 只在去向变化时排一次；平时回扫仍是 worker 每日 _kb_backlog
        new = {**old, "kind": d.kind, "why": d.why, "since": old.get("since") if not changed else now.isoformat()}
        if tried:
            new["web_tried"] = 1
        if web_url:                                    # 新网址重采：重采计时从本轮重新起算
            for k in ("refetch_at", "refetch_paused", "refetch_tick"):
                new.pop(k, None)
        if changed or d.kind == REJECT:              # #2243：去向已记驳回、版本却仍在审的，照样驳回
            acted[d.kind] += 1
            if d.kind == REJECT:
                _reject(db, v, d.why)
                if d.reason in (NO_SOURCE, RETRY_FAILED):      # #2362：回流采集（缺口池按原网址或依据文件名）
                    key = _url(v) or (v.ref_document or "").strip() or v.item.doc_id
                    signals.append(acquisition.Signal(key[:500], "external", f"reject-{vid}", impact=2))
                elif d.reason in (RETURNED, FLAG_RETURN) and (u := _url(v)):   # #2353 / #2504：原因回流供给端
                    signals.append(acquisition.Signal(u, "external", f"returned-{vid}", impact=3))
                if d.reason == FLAG_RETURN:
                    new["return_batch"] = batch
            elif d.kind == REFETCH:
                u = web_url or _url(v)
                if web_url:
                    new["web_url"] = web_url[:500]
                if u and not new.get("refetch_at"):        # 只重采一次（拍板 3）
                    signals.append(acquisition.Signal(u, "external", f"refetch-{vid}", impact=3))
                    new["refetch_at"] = now.isoformat()
            elif d.kind == AGENT and v.item.doc_type != "SRC" and vid not in busy and d.reason == "deadline_retry":
                # #2504：到期重排要真重审（带 retry），普通排队会被 run 判“已审过”跳过
                jobs.enqueue(db, "kb.agent_review", {"version_id": vid, "retry": True}, created_by=actor, max_attempts=3)
                busy.add(vid)
            elif (d.kind == AGENT and v.item.doc_type != "SRC" and vid not in busy
                  and d.reason not in ("agent_retry", EXHAUSTED_RETRY, EXHAUSTED_WAIT)):
                if agent_review.enqueue(db, v, actor) is not None:
                    busy.add(vid)
            elif d.kind == AGENT and "机密级" in d.why:
                need_recheck = True
        if (d.reason == "agent_retry" and vid not in busy
                and (not old.get("retry_at") or _age(old, "retry_at", now) * 24 >= RETRY_HOURS)):
            jobs.enqueue(db, "kb.agent_review", {"version_id": vid, "retry": True}, created_by=actor, max_attempts=3)
            new["agent_retry"], new["retry_at"] = int(old.get("agent_retry") or 0) + (not d.free), now.isoformat()
            if not changed:
                acted[AGENT] += 1
        if new.get("refetch_at") and d.kind != REJECT:     # #2299：派包为 0 的时长记为暂停，记点推到本轮
            new["refetch_paused"] = round(_refetch_paused(old, now, idle), 4) if old.get("refetch_at") else 0.0
            new["refetch_tick"] = now.isoformat()
        if d.reason == EXHAUSTED_RETRY and not old.get(EXHAUSTED_RETRY):    # #2362：重排满的放回一次
            if v.item.doc_type == "SRC":
                need_backfill = _requeue_fill(db, vid) or need_backfill
            elif vid not in busy:
                jobs.enqueue(db, "kb.agent_review", {"version_id": vid, "retry": True}, created_by=actor, max_attempts=3)
                busy.add(vid)
            new[EXHAUSTED_RETRY], new["retry_at"] = 1, now.isoformat()
        if (d.reason == MODEL_WAIT and not model_down
                and (not old.get("model_at") or _age(old, "model_at", now) * 24 >= RETRY_HOURS)):
            if v.item.doc_type == "SRC":                   # #2630：模型已恢复，自动重排（每 RETRY_HOURS 一次）
                _requeue_fill(db, vid)
                need_backfill = True
            elif vid not in busy:
                jobs.enqueue(db, "kb.agent_review", {"version_id": vid, "retry": True}, created_by=actor, max_attempts=3)
                busy.add(vid)
            new["model_retry"], new["model_at"] = int(old.get("model_retry") or 0) + 1, now.isoformat()
            acted[AGENT] += 1
        if d.reason == "deadline_retry":
            new["deadline_retry"] = 1                     # 到期只重排一次，再到期即驳回
        if d.reason == REPUBLISH:
            new["republish_batch"] = rbatch               # #2511：本轮回发布的批次号（undo_returns 按批次撤回）
        if r is None:
            r = KbReview(version_id=vid, reviewer=REVIEWER, review_role=ROLE, decision="flag")
            db.add(r)
        if new != old:
            r.comment, r.findings = f"在审去向：{LABELS[d.kind]}；{d.why}"[:1000], {"disposition": new}
    db.commit()
    rep = _republish(db, [vs[k] for k, d in got.items() if d.reason == REPUBLISH], actor, rbatch)
    out = {"published_2h": source_fill.progress(db, 2)["published"], "by_kind": counts, "acted": acted}
    stalled = stall(db, out)
    fresh = [k for k in stalled if k not in (_last(db).get("stalled") or [])]   # 同一段停滞只在第一轮触发
    kicked = _kick(db, fresh, got, vs, busy, actor, need_backfill or need_recheck) if fresh else 0
    if signals:
        with sources.official_whitelist(_whitelist(db)):
            gap_pool.record(db, signals)
    if need_recheck:
        source_fill.guard_recheck(db, actor, apply=True)       # 放回补全并排积压回扫
    elif need_backfill:
        source_fill.enqueue_daily(db)
        db.commit()
    total = int(db.scalar(select(func.count()).select_from(KbVersion).where(KbVersion.status == "in_review")) or 0)
    total += sum(1 for d in got.values() if d.kind == REJECT)       # 本轮驳回的已不在审，按本轮开始时计
    total += rep["republished"]                                     # #2511 本轮回发布的同理
    out = {"total": total, "none": total - sum(counts.values()), **out, "agent_no_record": _agent_no_record(db, got),
           **_reasons(got.values()), **_aged(db, got, now), "flag_returned": returned_n,
           "web_asked": web_asked, "web_found": web_found,
           "return_batch": batch if returned_n else "", "republished": rep["republished"],
           "republish_batch": rep["batch"], "model_down": model_down}
    audit.record(db, actor=actor, action=ACTION, result="allowed", total=total, by_kind=counts, acted=acted,
                 published_2h=out["published_2h"], stalled=stalled, manual_by_reason=out["manual_by_reason"],
                 human_required=out["human_required"], manual_overdue=out["manual_overdue"], kicked=kicked,
                 agent_no_record=out["agent_no_record"], manual_expired_by=out["manual_expired_by"],
                 auto_drain_by=out["auto_drain_by"], returned_by=out["returned_by"],
                 flag_return_by=out["flag_return_by"], flag_returned=returned_n, return_batch=out["return_batch"],
                 aged=out["aged"], aged_by_kind=out["aged_by_kind"], web_asked=web_asked, web_found=web_found,
                 model_down=model_down, confidential_by_source=out["confidential_by_source"])
    if stalled:
        log.error("知识在审去向停滞：%s 两轮条数不变、近 2 小时无新发布；已触发处理 %d 项",
                  "、".join(LABELS[k] for k in stalled), kicked)
    out["stalled"], out["kicked"] = stalled, kicked
    return out


def retry_temp(db: Session, actor: str, apply: bool = False) -> int:
    """#2319：知识审核 Agent 上次没判成只因模型不可用类（source_fill.TEMP_NOTES，如 mock 期“返回格式无法解析”）的在审版本，
    排一次重审（kb.agent_review retry，覆盖原记录），去向状态里的重排次数归零；已在队列、执行中的不重复排（幂等）。
    Agent 已判的（通过、存疑）和机密级拦截的不动。apply=False 只计数；审计只记条数。"""
    busy = _pending_agent_reviews(db)
    due: list[int] = []
    for v in db.scalars(select(KbVersion).options(selectinload(KbVersion.reviews))
                        .where(KbVersion.status == "in_review")):
        f = conflict_rules.latest_agent_findings(v)
        note = str(f.get("note") or "")
        if (v.id not in busy and agent_review.retry_due(f) == "failed"
                and any(n in note for n in source_fill.TEMP_NOTES)):
            due.append(v.id)
    if apply and due:
        now = utcnow()
        for vid in due:
            jobs.enqueue(db, "kb.agent_review", {"version_id": vid, "retry": True}, created_by=actor, max_attempts=3)
            r = _state_row(db, vid)
            if r is not None:
                old = dict((r.findings or {}).get("disposition") or {})
                old.pop("deadline_retry", None)
                r.findings = {**(r.findings or {}), "disposition": {**old, "agent_retry": 0, "retry_at": now.isoformat()}}
        db.commit()
        audit.record(db, actor=actor, action="kb.agent_review_retry_temp", result="allowed", queued=len(due))
    return len(due)


def _kick(db: Session, stalled: list[str], got: dict[int, Disposition], vs: dict[int, KbVersion], busy: set[int],
          actor: str, backfilled: bool) -> int:
    """#2269：停滞即触发处理——SRC 补排积压回扫（已有排队、执行中的不重复排），非 SRC 的 Agent 补全重排未在跑的
    知识审核 Agent；重采停滞等采集机回传，只告警不动作。返回排了几个任务。"""
    n = 0
    if not backfilled and (AUTO in stalled or AGENT in stalled):
        n += source_fill.enqueue_daily(db)
    if AGENT in stalled:
        for vid, d in got.items():
            v = vs[vid]
            if d.kind == AGENT and v.item.doc_type != "SRC" and vid not in busy:
                jobs.enqueue(db, "kb.agent_review", {"version_id": vid, "retry": True}, created_by=actor, max_attempts=3)
                busy.add(vid)
                n += 1
    db.commit()
    return n


def check(db: Session, now: datetime | None = None, max_hours: float = 3) -> list[str]:
    """#2269 看门狗（部署机每小时 kb_disposition_check.sh 调）：读最近一轮 kb.disposition 审计，返回要发群的告警行
    （停滞、人工卡超时须人、超过 max_hours 小时没跑一轮）；没有告警返回空表。只出条数。"""
    now = now or utcnow()
    row = db.execute(select(AuditLog.at, AuditLog.detail).where(AuditLog.action == ACTION)
                     .order_by(AuditLog.id.desc()).limit(1)).first()
    if row is None:
        return []                                         # 从没跑过（新部署）：不报
    hours = (now - aware(row[0])).total_seconds() / 3600
    out = [f"知识在审去向 {int(hours)} 小时没跑一轮（worker 每小时一轮），先查 worker；#2269"] if hours > max_hours else []
    try:
        d = json.loads(row[1] or "{}")
    except ValueError:
        return out
    if d.get("stalled"):
        out.append("知识在审去向停滞：" + "、".join(LABELS.get(k, k) for k in d["stalled"])
                   + f"（在审 {d.get('total', 0)}，近 2 小时无新发布），已自动触发处理 {d.get('kicked', 0)} 项；#2269")
    if d.get("manual_overdue"):
        out.append(f"知识人工卡超时限须人处理 {d['manual_overdue']} 条（须人担责 {d.get('human_required', 0)}），"
                   "请知识专家处理；#2269")
    ex = d.get("manual_expired_by") or {}
    if isinstance(ex, dict) and sum(ex.values()):
        out.append(f"知识人工卡在审超 {MANUAL_MAX_DAYS} 天无人处理，本轮按类别批量驳回 {sum(ex.values())} 条（"
                   + "、".join(f"{MANUAL_REASONS.get(k, k)} {n}" for k, n in sorted(ex.items()))
                   + "），驳回不删除，可重采或补原件后重新提交；#2300")
    conf = d.get("confidential_by_source") or {}
    if isinstance(conf, dict) and conf:
        out.append(f"知识补全前机密级预检：本轮 {len(conf)} 份原件整批命中，共 {sum(conf.values())} 条按来源整批驳回"
                   "（两档都不收，起草/采集侧请把这些来源标“不收”，不再进补全）；#2630")
    human = int(d.get("human_required") or 0)
    if human and not db.scalar(select(AuditLog.id).where(AuditLog.action == OWNER_ACTION,
                                                         AuditLog.at >= now - timedelta(hours=OWNER_HOURS)).limit(1)):
        out.append(f"知识人工卡须人担责 {human} 条，近 {OWNER_HOURS} 小时没推负责人（每天 10 条），"
                   "查部署机 cron scripts/kb_disposition_check.sh 与 KB_DISPOSITION_OWNER_CMD；#2598")
    aged = int(d.get("aged") or 0)
    if aged and aged >= _prev_aged(db, aged):
        out.append(f"知识在审超 {AGED_DAYS} 天未流出 {aged} 条，较上一轮未下降（"
                   + "、".join(f"{LABELS.get(k, k)} {n}" for k, n in (d.get("aged_by_kind") or {}).items() if n)
                   + "）；#2504")
    return out


def _prev_aged(db: Session, default: int) -> int:
    """上一轮（倒数第二条 kb.disposition 审计）的 aged；没有上一轮按本轮算（第一次见到就报）。"""
    rows = db.scalars(select(AuditLog.detail).where(AuditLog.action == ACTION).order_by(AuditLog.id.desc())
                      .limit(2)).all()
    try:
        return int(json.loads(rows[1] or "{}").get("aged") or 0) if len(rows) > 1 else default
    except (ValueError, TypeError, AttributeError):
        return default


def undo_returns(db: Session, batch: str, actor: str, apply: bool = False) -> dict:
    """#2504：按批次撤回程序退回（FLAG_RETURN）——版本改回在审、删平台驳回记录，去向状态标 undone（留人工，不再退回）。
    条目已有更新版本或已下线的不撤回（skipped）。apply=False 只计数；审计只记批次与条数。
    #2511：republish- 开头的批次撤回整批撤回后的回发布（见 undo_republish）。"""
    if batch.startswith("republish-"):
        return undo_republish(db, batch, actor, apply)
    picked: list[tuple[KbReview, KbVersion]] = []
    skipped = 0
    for r, v in db.execute(select(KbReview, KbVersion).join(KbVersion, KbVersion.id == KbReview.version_id)
                           .where(KbReview.reviewer == REVIEWER, KbReview.review_role == ROLE,
                                  KbVersion.status == "rejected")).tuples():
        st = (r.findings or {}).get("disposition") or {}
        if not batch or st.get("return_batch") != batch:
            continue
        newer = db.scalar(select(KbVersion.id).where(KbVersion.item_id == v.item_id, KbVersion.version > v.version)
                          .limit(1))
        if newer is not None or v.item.retired:
            skipped += 1
            continue
        picked.append((r, v))
    if apply and picked:
        now = utcnow().isoformat()
        for r, v in picked:
            pr = db.scalar(select(KbReview).where(KbReview.version_id == v.id, KbReview.reviewer == autopublish.PLATFORM,
                                                  KbReview.review_role == autopublish.PLATFORM))
            if pr is not None:
                db.delete(pr)
            v.status = "in_review"
            st = dict((r.findings or {}).get("disposition") or {})
            r.findings = {"disposition": {**st, "kind": MANUAL, "since": now, "undone": 1}}
            r.comment = f"在审去向：{LABELS[MANUAL]}；程序退回批次 {batch} 已撤回，留人工看标出的问题"
        db.commit()
        audit.record(db, actor=actor, action=UNDO_ACTION, result="allowed", batch=batch, undone=len(picked),
                     skipped=skipped)
    return {"batch": batch, "total": len(picked), "skipped": skipped, "applied": bool(apply and picked)}


def _republish(db: Session, picked: list[KbVersion], actor: str, batch: str) -> dict:
    """#2511：整批撤回的版本逐条回发布——没抽过的标 100% 重抽检，候选影子期开着落候选，关着直接发布
    （发布前检查拦下的留在审，计 blocked）。审计只记批次与条数。"""
    n = {"republished": 0, "passed": 0, "resample": 0, "blocked": 0}
    for v in picked:
        db.refresh(v, ["status"])
        if v.status != "in_review":
            continue
        passed = v.sample_state == "passed"
        try:
            if not candidate.enabled():
                rv.publish_gate(db, v)
            if not passed:
                v.sample_state = "pending"
            v.candidate_result = ""
            db.commit()
            candidate.stage(db, v, actor) if candidate.enabled() else rv.publish(db, v)
        except rv.ReviewError:
            db.rollback()
            n["blocked"] += 1
            continue
        n["republished"] += 1
        n["passed" if passed else "resample"] += 1
    if n["republished"] or n["blocked"]:
        audit.record(db, actor=actor, action=REPUBLISH_ACTION, result="allowed", batch=batch, **n)
    return {**n, "batch": batch if n["republished"] else ""}


def republish(db: Session, actor: str, apply: bool = False, now: datetime | None = None) -> dict:
    """#2511 运维命令：列出（apply=False）或立即执行整批撤回版本的逐条回发布（apply=True 跑一轮 execute）。只出条数。"""
    got = disposition_all(db, now)
    picks = [d for d in got.values() if d.reason in (REPUBLISH, REPUBLISH_WAIT)]
    out = {"total": sum(d.reason == REPUBLISH for d in picks), "wait": sum(d.reason == REPUBLISH_WAIT for d in picks),
           "passed": sum(d.reason == REPUBLISH and d.sub == "passed" for d in picks),
           "resample": sum(d.reason == REPUBLISH and d.sub == "resample" for d in picks),
           "rejected": sum(d.reason == RETURNED for vid, d in got.items()
                           if db.scalar(select(KbVersion.candidate_result).where(KbVersion.id == vid))
                           == autopublish.ROLLED_BACK),
           "applied": False, "batch": ""}
    if apply and (out["total"] or out["rejected"]):
        ran = execute(db, actor, now)
        out["applied"], out["batch"] = True, ran["republish_batch"]
    return out


def undo_republish(db: Session, batch: str, actor: str, apply: bool = False) -> dict:
    """#2511：按批次撤回回发布——候选退回在审，已发布的撤回（之前的现行版本恢复），都记回 rolled_back；
    去向状态标 undone（留人工，不再回发布）。条目已有更新版本或已下线的不撤回（skipped）。"""
    picked: list[tuple[KbReview, KbVersion]] = []
    skipped = 0
    for r, v in db.execute(select(KbReview, KbVersion).join(KbVersion, KbVersion.id == KbReview.version_id)
                           .where(KbReview.reviewer == REVIEWER, KbReview.review_role == ROLE,
                                  KbVersion.status.in_((candidate.STATUS, "published")))).tuples():
        if ((r.findings or {}).get("disposition") or {}).get("republish_batch") != batch:
            continue
        newer = db.scalar(select(KbVersion.id).where(KbVersion.item_id == v.item_id, KbVersion.version > v.version)
                          .limit(1))
        if newer is not None or v.item.retired:
            skipped += 1
            continue
        picked.append((r, v))
    if apply and picked:
        now = utcnow().isoformat()
        for r, v in picked:
            if v.status == candidate.STATUS:
                candidate.return_to_review(db, v, actor, "republish_undo")
                if v.sample_state == "pending":
                    v.sample_state = ""
                v.candidate_result = autopublish.ROLLED_BACK
            else:
                ingest_run.withdraw(db, v, actor, autopublish.ROLLED_BACK)
            st = dict((r.findings or {}).get("disposition") or {})
            r.findings = {"disposition": {**st, "kind": MANUAL, "since": now, "undone": 1}}
            r.comment = f"在审去向：{LABELS[MANUAL]}；整批撤回后回发布批次 {batch} 已撤销，留人工定"
            db.commit()
        audit.record(db, actor=actor, action=UNDO_ACTION, result="allowed", batch=batch, undone=len(picked),
                     skipped=skipped)
    return {"batch": batch, "total": len(picked), "skipped": skipped, "applied": bool(apply and picked)}


def owner_digest(db: Session, n: int = OWNER_DAILY, now: datetime | None = None) -> dict:
    """#2300：须人担责的人工卡（HUMAN_REASONS）按无人处理天数挑最老的 n 条，供每天推负责人；
    返回 total（须人担责总条数）、items（版本编号、条目编号、标题、类别、天数、距批量驳回天数）、by_reason。
    审计只记条数与按类别计数，不记标题。"""
    now = now or utcnow()
    human: dict[int, datetime] = {}
    got = {vid: d for vid, d in disposition_all(db, now, human).items()
           if d.kind == MANUAL and d.reason in HUMAN_REASONS}
    vs = {v.id: v for v in db.scalars(select(KbVersion).options(selectinload(KbVersion.item))
                                      .where(KbVersion.id.in_(list(got))))} if got else {}
    age = {vid: idle_days(vs[vid], human.get(vid), now) for vid in got}
    owner = {vid: vs[vid].item.owner or "" for vid in got}          # #2353：逐条有责任人，按专长派的优先
    if got:
        owner.update(db.execute(select(KbReviewAssignment.version_id, KbReviewAssignment.assignee)
                                .where(KbReviewAssignment.version_id.in_(list(got)))).tuples().all())
    pick = sorted(got, key=lambda vid: (-age[vid], vid))[:max(n, 0)]
    by: dict[str, int] = defaultdict(int)
    for d in got.values():
        by[d.reason] += 1
    items = [{"version_id": vid, "doc_id": vs[vid].item.doc_id, "version": vs[vid].version,
              "title": (vs[vid].title or "")[:30], "reason": got[vid].reason,
              "label": MANUAL_REASONS[got[vid].reason], "days": int(age[vid]), "owner": owner[vid],
              "days_left": None if got[vid].reason == BOUNDARY else max(0, round(MANUAL_MAX_DAYS - age[vid]))}
             for vid in pick]
    unowned = sum(1 for vid in got if not owner[vid])
    audit.record(db, actor=autopublish.PLATFORM, action=OWNER_ACTION, result="allowed", total=len(got),
                 pushed=len(items), by_reason=dict(by), unowned=unowned)
    return {"total": len(got), "items": items, "by_reason": dict(by), "unowned": unowned}


def owner_text(got: dict) -> str:
    """owner_digest → 推负责人的一段中文（首行总数，其后每条一行）。"""
    items = got["items"]
    if not items:
        return "知识人工卡没有须人担责的条目"
    head = (f"知识人工卡须人担责 {got['total']} 条，今日推最老 {len(items)} 条请定（在审超 {MANUAL_MAX_DAYS} 天"
            "无人处理将按类别批量驳回，资质边界类除外，可重采后重新提交）：")

    def left(x: dict) -> str:
        return "资质边界不到期驳回" if x.get("days_left") is None else f"{x['days_left']} 天后批量驳回"
    return "\n".join([head] + [f"{i}. {x['doc_id']} 第 {x['version']} 版（版本 {x['version_id']}）｜{x['label']}｜"
                               f"责任人 {x.get('owner') or '未派，负责人定'}｜无人处理 {x['days']} 天，{left(x)}｜"
                               f"{x['title']}" for i, x in enumerate(items, 1)])


def _last(db: Session) -> dict:
    """最近一轮 kb.disposition 审计的明细（没有或解析不了为空）。"""
    detail = db.scalar(select(AuditLog.detail).where(AuditLog.action == ACTION).order_by(AuditLog.id.desc()).limit(1))
    try:
        return dict(json.loads(detail or "{}"))
    except (ValueError, TypeError):
        return {}


def stall(db: Session, cur: dict) -> list[str]:
    """看门狗：与上一轮比，条数不变、本轮无动作且近 2 小时无新发布的去向（自动发布、Agent 补全、重采）记停滞。"""
    if cur["published_2h"]:
        return []
    prev = _last(db).get("by_kind") or {}
    return [k for k in (AUTO, AGENT, REFETCH)
            if cur["by_kind"][k] and prev.get(k) == cur["by_kind"][k] and not cur["acted"][k]]

