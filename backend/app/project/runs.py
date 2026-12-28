"""交付链编排（M3 ④；二期 A2～A5 起步骤来自项目配置快照），平台自写流程控制（决策记录 2026-11-10，不用 LangGraph）。

SOC 的步骤（《Agent组开发项目方案》第五节，配置在 products/soc.yaml）：
  ③ facts       调研访谈 Agent：读本项目证据（纪要、资料、现场观察）→ 写 D3 事实清单
  ④ gap         依据与差距分析 Agent：读 D3、检索依据库 → 差距分析表、业务影响 TOP 5、依据库缺口（存运行记录）
  ④ draft       报告与客户沟通 Agent：读差距分析和 D3 → 写 D4 现状评估报告初稿（四期 D4 从第 7 步前移；差距分析得出草稿发现时
                平台先发“发现表确认”卡，顾问确认发现表后才起草，见 _ask_to_confirm_findings、on_card_resolved）
  ⑤ design      方案与制度设计 Agent：读差距分析和 D3 → 目标运营模型、路线图草案（存运行记录；方案取舍发卡暂停）
  ⑥ policy      方案与制度设计 Agent：读目标运营模型和 D3 → 写 D6 制度文件包
  ⑦ design_doc  报告与客户沟通 Agent：读目标运营模型和差距分析 → 写 D5 设计方案
  ⑦ roadmap     报告与客户沟通 Agent：同上 → 写 D7 实施路线图
  ⑦ briefing    报告与客户沟通 Agent：读 D4、D5、D7 → 写 D8 高层汇报（四期 A39：先给发现表与 D5 / D7 要点，见 briefing.py）
  没有 doc.generate 授权的 Agent（依据与差距分析、方案设计）产出存运行记录，按 inputs 的 run:<key> 交给后续步骤。
  输入按配置 inputs 拼（_step_inputs）：第一项是主输入，没有内容本步失败。

规则：
- 每一步是一个后台任务（jobs 种类 agent_run.step），可重复执行：任务开始先看运行状态，不是 queued 就什么也不做。
- Agent 读写项目区一律经工具层 tools.invoke（授权、硬规则、成员检查、审计）：证据经 project.evidence，
  写交付件经 doc.generate，发卡经 confirm.create，检索经 kb.search / basis.lookup（app/agents/knowledge.py）。
  上一步交付件的正文由平台按发起人的成员身份读出交给下一步（依据与差距分析 Agent 没有 doc.generate 授权）。
- 模型调用只经网关 gateway.complete；用量记 usage.record；审计只记编号、步骤、字数、用量，不记提示和产出原文。
- 停下来问：没有任何证据时发“证据不足”卡、停在本步；模型在输出里提出的确认卡照发，本步产出照写，
  停在下一步之前。顾问把本次运行等待的卡都处理完后自动继续，处理结果作为“顾问已确认事项”交给后续步骤。
- 严格保护（M4 ④b）：证据是去标识摘要卡 S-xx（经 project.evidence），输出加 STRICT_RULES（标 [S-xx]、只用占位符）；
  写入时平台查占位符，不过的本步失败（不保存）。同一项目同时只能有一个未结束的运行；
  要写入的交付件（任何一步的 output）已签署的不跑（422，测试 #41）。
- 取消（测试 #41）：取消与 worker 改运行状态都先锁住运行这一行（SELECT … FOR UPDATE）再判断状态，
  worker 不会把“已取消”改回去。模型返回后、写入交付件和发卡之前再看一次状态，已取消就什么也不写；
  正在写入的那一小段里取消的，本步写完即停，运行保持“已取消”，不再发下一步。
- 最后一步的卡处理完直接结束运行（done），不再排任务（测试 #41）。
- 失败：模型暂时不可用按任务重试（最多 MAX_ATTEMPTS 次），机密级拦截、授权拒绝、输出格式不对等直接失败，
  失败原因只写类别，不含客户原文。
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call, knowledge, registry, runtime, slots, tools
from ..core import audit
from ..core.config import get_settings
from ..core.db import SessionLocal, utcnow
from ..models import AgentRun, AgentRunStep, Confirmation, Project, ProjectMember, User
from ..products import config
from ..services import config_registry, gateway, guard, injection, jobs, runtime_config, usage
from . import cards as cards_svc
from . import assessment, briefing, card_model, configs, findings
from . import consistency, customizations, deliverables, multifile, profile, revision_features

JOB_KIND = "agent_run.step"
FACTS_JOB = "agent_run.facts"    # issue 2150（负责人 12-24 选 1）：回收完成关口放行后平台排一次，只生成 D3
FACTS_ONLY = "facts-only"        # 只跑 D3 那一步的运行（agent_runs.chain 记这个，不加列）
FACTS_DELIVERABLE = "D3"
MAX_ATTEMPTS = 3
ACTIVE = ("queued", "running", "waiting")
EVIDENCE_CHARS = 6000        # 每条证据最多交给模型的字数
INPUT_CHARS = 24000          # 一步的输入材料总字数上限
MAX_CONDENSE = 4             # 证据超过上限时最多分几批提炼（每批不超过 INPUT_CHARS）
def _missing_title(step: Step, missing: list[str]) -> str:
    return f"第 {step.number} 步{step.name}缺少必需知识：{'、'.join(missing)}"[:200]


def _answered(db: Session, run: AgentRun, title: str) -> bool:
    return db.scalar(select(Confirmation.id).where(Confirmation.id.in_(run.card_ids or [-1]),
                                                   Confirmation.status == "resolved",
                                                   Confirmation.title == title)) is not None


def _ask_for_knowledge(db: Session, user: User, project: Project, run: AgentRun, step: Step,
                       record: AgentRunStep, asm: slots.Assembly) -> None:
    """必需知识槽位库里没有（三期 A12）：发“知识不足”卡，停在本步；处理卡后重跑本步，同一缺口本次运行不再问。"""
    db.refresh(run)
    if run.status != "running":
        raise StepCancelled()
    args = {"kind": "知识不足", "title": _missing_title(step, asm.missing_required),
            "options": ["A 按现有知识起草，缺的部分标【依据待核实】", "B 暂停：取消本次运行，补齐知识后重新发起"],
            "recommendation": "A", "reason": "本步知识清单里的必需槽位在知识库中没有已发布条目",
            "impact": "选 A 后平台重新检索并起草，缺的部分不硬写；知识补齐后重新发起可装配进来"}
    if step.deliverable:
        args["deliverable"] = step.deliverable
    r = tools.invoke(db, user, step.agent, "confirm.create", args, project.code)
    record.status, record.finished_at = "waiting", utcnow()
    record.refs = {**record.refs, "cards": [r["id"]], "slots": asm.report}
    db.add(record)
    if _lock(db, run) != "running":
        record.status = "cancelled"
        db.commit()
        return
    run.card_ids = [*run.card_ids, r["id"]]
    run.status, run.waiting_cards, run.updated_at = "waiting", [r["id"]], utcnow()
    audit.record(db, actor="worker", action="run.step", result="allowed", project_code=project.code, run_id=run.id,
                 step=step.key, agent=step.agent, cards=1, missing=len(asm.missing_required), next="waiting",
                 reason="knowledge_missing")
    db.commit()


CONDENSE_MARK = "【证据要点提炼】"
CONDENSE_RULES = ("把下面的证据提炼成要点，供后续起草使用：只写与安全管理、运营、技术现状和问题有关的事实，"
                  "每条要点末尾保留来源编号（如 [D-01] [I-02] [O-03] [S-01]），不推断、不评价，"
                  "不写人名、机构名和网络标识；只输出要点列表。")
MAX_CARDS = 3                # 一步最多发几张确认卡
FINDINGS_KIND = "发现表确认"   # 四期 D4：差距分析后平台发的检查点卡（confirmations.KINDS）


@dataclass(frozen=True)
class Step:
    key: str
    number: int              # 交付链第几步
    agent: str
    deliverable: str         # 写入的交付件；空 = 产出存运行记录
    name: str
    inputs: tuple[str, ...] = ()
    query: str = ""          # 检索查询的固定部分
    instruction: str = ""    # 已填好变量的任务说明
    slots: tuple[dict, ...] = ()   # 三期 A12：本步的知识槽位（agents/slots.py）


def chain_of(snap: dict) -> tuple[Step, ...]:
    """快照里的交付链（任务说明、检索词已在 config.compose 里填好变量、拼好模块说明）。"""
    return tuple(Step(s["key"], s["number"], s["agent"], s["output"], s["name"], tuple(s["inputs"]), s["query"],
                      s["instruction"], tuple(s.get("slots") or ())) for s in config.check_snapshot(snap)["chain"])


def steps(db: Session, project: Project) -> tuple[Step, ...]:
    """本项目的交付链步骤，只读项目配置快照（二期 A4）。配置有问题抛 config.CatalogError。
    五期 A57：项目经理确认整份去掉的交付件，写它的步骤不跑；在运行中途去掉的，按去掉后的步骤序号接着走。"""
    drops = customizations.dropped(db, project)
    return tuple(s for s in chain_of(configs.snapshot(db, project)) if s.deliverable not in drops)


def step_names(db: Session, project: Project) -> dict[str, str]:
    try:
        return {s.key: f"第 {s.number} 步 {s.name}" for s in steps(db, project)}
    except config.CatalogError:
        return {}


OUTPUT_RULES = (
    "输出格式（平台据此解析，必须遵守）：\n"
    "1. 用 Markdown，每一章以“## 章节标题”开头，2～10 章；章节标题不超过 60 字，不要编号前缀以外的符号。\n"
    "2. 每条结论后标注来源：客户证据 [I-01] [D-02] [O-01]，知识库依据【依据：文件名 版本号 条款号｜依据库 ID】"
    "（依据库 ID 只用知识库检索结果里有的），推断 [推断]；不得编造证据编号和依据库 ID。\n"
    "3. 需要顾问拍板或补证时，在全文最后附一个代码块，语言标记写“确认卡”，内容是 JSON 数组，每张卡："
    '{"kind": "方案取舍|来源冲突|证据不足|范围确认", "title": "一句话问题", "options": ["A …", "B …"], '
    '"recommendation": "A", "reason": "推荐理由", "impact": "不同选择的影响"}。最多 3 张；没有就不要附。\n'
    "4. 只写客户代号，不写客户真实名称、人名、口令、IP 等机密级内容。"
)

STRICT_RULES = (
    "严格保护项目（占位符版本）：本项目的证据只有客户审阅过的去标识摘要卡 S-xx。来源标注写 [S-02]；"
    "摘要卡里的现场证据编号只能写成“现场 D-03”，不加方括号；机构、人员、系统一律用占位符（【客户】【人员1】【系统A】），"
    "不写真实名称、职务加姓、IP、域名、产品名和版本号，不引用原话。"
)

class RunError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class StepFailed(Exception):
    """本步失败、不再重试。message 只写类别，不含客户原文。"""


class StepRetry(Exception):
    """本步暂时失败（模型不可用、输出格式不对），按任务重试。"""


class StepCancelled(Exception):
    """运行在本步执行期间被取消：不再写入、不再继续。"""


def _lock(db: Session, run: AgentRun) -> str:
    """锁住运行这一行并读最新状态（PostgreSQL 行锁，到本事务提交为止）。"""
    db.refresh(run, with_for_update=True)
    return run.status


# ---- 发起、取消、确认卡处理后继续 ----

def preflight(db: Session, project: Project) -> tuple[int, str, str] | None:
    """发起前检查：不能发起时返回 (状态码, 拒绝原因, 说明)，可以返回 None（自动发起也用，C5）。"""
    if project.tier == "strict" and cards_svc.active_consent(db, project) is None:
        return 422, "no_consent", "严格保护项目没有有效的客户书面同意（未登记或已撤回），交付链不能运行"
    active = db.scalar(select(AgentRun).where(AgentRun.project_id == project.id, AgentRun.status.in_(ACTIVE)))
    if active is not None and active.status == "waiting" and _resume(db, project, active, "platform"):
        db.refresh(active)                              # #689：在等的卡已被旁路处理完，续跑而不是一直挂着
    if active is not None and active.status in ACTIVE:
        return 409, "active_run", f"本项目已有未结束的交付链运行（#{active.id}），请等它结束或先取消"
    try:
        chain = steps(db, project)
    except config.CatalogError as e:
        return 503, "catalog", f"服务产品配置有问题，交付链暂不可用：{e}"
    signed = [s.deliverable for s in chain if s.deliverable and getattr(
        deliverables.get_deliverable(db, project, s.deliverable), "status", "") == "signed"]
    if signed:
        return 422, "signed", f"{'、'.join(signed)} 已签署，交付链不能再改写"
    for s in chain:
        try:
            runtime.ready_doc(db, s.agent)
        except runtime.AgentNotReady as e:
            return 409, "agent_not_ready", str(e)
    return None


def end_index(db: Session, project: Project, run: AgentRun) -> int:
    """运行走到第几步结束：只生成 D3 的运行到写 D3 那一步为止，其余走完整条链。"""
    chain = steps(db, project)
    if run.chain == FACTS_ONLY:
        return next((i + 1 for i, s in enumerate(chain) if s.deliverable == FACTS_DELIVERABLE), 0)
    return len(chain)


def _has_body(d: object) -> bool:
    return any(s.current_version for s in getattr(d, "sections", None) or ())


def facts_skip(db: Session, project: Project, regenerate: bool = False) -> str:
    """只生成 D3 的运行不发起的原因（空串表示可以发起）：可重复执行，已有正文、已签署、已有运行都不动。
    regenerate：项目经理“重新生成”（issue 2301：评审有“重要”项），已有正文也发起，已签署仍不动。"""
    from . import practice

    if project.deleted_at is not None or project.accepted_on is not None or project.terminated_on is not None:
        return "closed"
    if practice.is_practice(project.code):
        return "practice"
    if project.tier == "strict" and cards_svc.active_consent(db, project) is None:
        return "no_consent"
    if db.scalar(select(AgentRun.id).where(AgentRun.project_id == project.id, AgentRun.status.in_(ACTIVE))
                 .limit(1)) is not None:
        return "active_run"
    try:
        step = next((s for s in steps(db, project) if s.deliverable == FACTS_DELIVERABLE), None)
    except config.CatalogError:
        return "catalog"
    if step is None:
        return "no_step"
    d = deliverables.get_deliverable(db, project, FACTS_DELIVERABLE)
    if d is None or getattr(d, "status", "") == "signed" or (_has_body(d) and not regenerate):
        return "signed" if regenerate else "has_body"
    try:
        runtime.ready_doc(db, step.agent)
    except runtime.AgentNotReady:
        return "agent_not_ready"
    return ""


def start_facts(db: Session, user: User, project: Project, trigger: str = "",
                regenerate: bool = False) -> AgentRun | None:
    """只生成 D3：从写 D3 那一步开始、到它为止；不能发起时返回 None（不报错，平台规则调用）。
    issue 2202：不发起也落审计（run.start result=skipped reason=…），D3 页由 facts_hint 给一行原因，不再静默。"""
    reason = facts_skip(db, project, regenerate)
    if reason:
        audit.record(db, actor=user.username, action="run.start", result="skipped", project_code=project.code,
                     only=FACTS_DELIVERABLE, reason=reason, **({"trigger": trigger} if trigger else {}))
        db.commit()
        return None
    chain = steps(db, project)
    idx = next(i for i, s in enumerate(chain) if s.deliverable == FACTS_DELIVERABLE)
    run = AgentRun(project_id=project.id, chain=FACTS_ONLY, status="queued", step_index=idx, waiting_cards=[],
                   card_ids=[], created_by=user.username, config_sha=config_sha(db, project))
    db.add(run)
    db.flush()
    runtime_config.sync(db)
    audit.record(db, actor=user.username, action="run.start", result="allowed", project_code=project.code, run_id=run.id,
                 config_registry_sha=config_registry.effective_sha(db), only=FACTS_DELIVERABLE,
                 **({"trigger": trigger} if trigger else {}))
    db.commit()
    _enqueue(db, run, project)
    db.refresh(run)
    return run


FACTS_SKIP_TEXT = {
    "closed": "项目已结束", "practice": "练习项目不自动发起", "no_consent": "严格保护项目没有有效的客户书面同意",
    "signed": "事实清单已签署，不能再重新生成", "active_run": "交付链还有运行没结束，等它结束再重新生成",
    "catalog": "服务产品配置有问题", "no_step": "交付链里没有写 D3 的步骤", "agent_not_ready": "写 D3 的 Agent 暂不可用",
}


def facts_hint(db: Session, project: Project) -> str:
    """issue 2202：回收完成关口放行后 D3 还没有正文时，D3 页的一行说明（为什么还没生成、卡在哪）；其余情况空串。"""
    from . import collect_summary

    d = deliverables.get_deliverable(db, project, FACTS_DELIVERABLE)
    if d is None or d.status == "signed" or _has_body(d) or collect_summary.released(db, project) is None:
        return ""
    run = db.scalar(select(AgentRun).where(AgentRun.project_id == project.id, AgentRun.status.in_(ACTIVE))
                    .order_by(AgentRun.id.desc()).limit(1))
    if run is not None and run.status == "waiting":
        cards = list(db.scalars(select(Confirmation).where(Confirmation.id.in_(run.waiting_cards or [-1]),
                                                           Confirmation.status == "open")))
        what = "；".join(f"{c.kind}：{c.title}" for c in cards[:2]) or "确认卡"
        return f"事实清单运行在等确认卡（{what}），处理确认卡后继续生成 D3"
    if run is not None:
        return f"交付链运行中（运行 {run.id}），D3 生成后显示在这里"
    last = db.scalar(select(AgentRun).where(AgentRun.project_id == project.id, AgentRun.chain == FACTS_ONLY)
                     .order_by(AgentRun.id.desc()).limit(1))
    if last is not None and last.status == "failed":
        return f"事实清单运行失败：{last.error or '原因未记录'}"
    if last is not None and last.status == "cancelled":
        return "事实清单运行已取消，可在交付链里重新发起"
    reason = facts_skip(db, project)
    if reason:
        return f"回收完成关口已放行，未发起事实清单运行：{FACTS_SKIP_TEXT.get(reason, reason)}"
    return "回收完成关口已放行，事实清单运行排队中"


@jobs.handler(FACTS_JOB, with_db=True)
def _facts_job(db: Session, payload: dict, ctx: jobs.JobContext | None) -> None:
    """回收完成关口放行后排的任务：发起人是放行的项目经理（已不是成员或停用就不发起）。可重复执行。"""
    from ..core.permissions import is_manager

    project = db.scalar(select(Project).where(Project.code == str(payload.get("project", ""))))
    user = db.scalar(select(User).where(User.username == str(payload.get("by", ""))))
    if project is None or user is None or not user.is_active or not is_manager(db, project, user):
        return
    start_facts(db, user, project, trigger=str(payload.get("trigger", "")))


def config_sha(db: Session, project: Project) -> str:
    """本项目交付链的配置哈希（4A v4.0 §7.2 埋点）：配置快照、各步 Agent 的提示词版本和模型档、各档模型名。

    同一哈希的运行可以放在一起比较效果；任何一项变了哈希就变。只含配置，不含项目内容。"""
    try:
        snap = configs.snapshot(db, project)
    except config.CatalogError:
        snap = {}
    agents = {}
    for s in (snap.get("chain") or []):
        doc = registry.load(s.get("agent", ""))
        agents[s.get("agent", "")] = [doc.version, doc.level] if doc is not None else []
    st = get_settings()
    models = [st.llm_model_reasoning, st.llm_model_standard, st.llm_model_light, st.llm_model_tools, st.embed_model,
              st.rerank_model]
    raw = json.dumps({"snapshot": snap, "agents": agents, "models": models}, ensure_ascii=False, sort_keys=True,
                     default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def start(db: Session, user: User, project: Project, trigger: str = "") -> AgentRun:
    """发起交付链。trigger：平台规则自动发起时写规则名（app/project/autoflow.py），进审计。"""
    action = "run.start"
    refused = preflight(db, project)
    if refused is not None:
        status, reason, message = refused
        _deny(db, user, project, action, reason)
        raise RunError(status, message)
    run = AgentRun(project_id=project.id, chain=project.tier, status="queued", step_index=0, waiting_cards=[], card_ids=[],
                   created_by=user.username, config_sha=config_sha(db, project))
    db.add(run)
    db.flush()
    runtime_config.sync(db)   # G3②：其他进程改过运行层配置时先追上
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code, run_id=run.id,
                 config_registry_sha=config_registry.effective_sha(db), **({"trigger": trigger} if trigger else {}))
    db.commit()
    _enqueue(db, run, project)
    db.refresh(run)
    return run


def cancel(db: Session, user: User, project: Project, run: AgentRun) -> AgentRun:
    if _lock(db, run) not in ACTIVE:
        raise RunError(409, "这次运行已经结束，不能取消")
    run.status, run.waiting_cards = "cancelled", []
    run.updated_at = run.finished_at = utcnow()
    audit.record(db, actor=user.username, action="run.cancel", result="allowed", project_code=project.code,
                 run_id=run.id, step=_step_key(db, project, run))
    db.commit()
    db.refresh(run)
    return run


def on_card_resolved(db: Session, card: Confirmation) -> AgentRun | None:
    """顾问处理了一张卡：如果某次运行在等这张卡、且它等的卡都处理完了，就继续跑。
    发现表确认卡（四期 D4）：选 B 取消在等它的运行，发现保持草稿；其余（选 A 或写意见）草稿发现转为已确认，意见交给后续步骤。"""
    rejected = card.kind == FINDINGS_KIND and card.choice == "B"
    if card.kind == FINDINGS_KIND and not rejected:
        findings.confirm_drafts(db, card.project)
        db.commit()
    runs = db.scalars(select(AgentRun).where(AgentRun.project_id == card.project_id, AgentRun.status == "waiting"))
    for run in runs:
        if card.id not in (run.waiting_cards or []):
            continue
        if rejected:
            if _lock(db, run) == "waiting":
                run.status, run.waiting_cards = "cancelled", []
                run.updated_at = run.finished_at = utcnow()
                audit.record(db, actor=card.resolved_by or "system", action="run.cancel", result="allowed",
                             project_code=card.project.code, run_id=run.id, step=_step_key(db, card.project, run),
                             reason="findings_rejected")
            db.commit()
            return run
        return run if _resume(db, card.project, run, card.resolved_by or "system") else None
    return None


def _resume(db: Session, project: Project, run: AgentRun, actor: str) -> bool:
    """在等的卡都处理完了就继续（最后一步发的卡：处理完就结束）；还有没处理的卡或已不在等，返回 False。"""
    pending = db.scalars(select(Confirmation.id).where(Confirmation.id.in_(run.waiting_cards or []),
                                                       Confirmation.status == "open")).all()
    if pending:
        return False
    if _lock(db, run) != "waiting":
        db.commit()
        return False
    finished = run.step_index >= end_index(db, project, run)
    run.status, run.waiting_cards, run.updated_at = ("done" if finished else "queued"), [], utcnow()
    if finished:
        run.finished_at = run.updated_at
    audit.record(db, actor=actor, action="run.resume", result="allowed",
                 project_code=project.code, run_id=run.id, step=_step_key(db, project, run), next=run.status)
    db.commit()
    if finished:
        _after_done(db, run)
    else:
        _enqueue(db, run, project)
    return True


def list_runs(db: Session, project: Project) -> list[AgentRun]:
    return list(db.scalars(select(AgentRun).where(AgentRun.project_id == project.id).order_by(AgentRun.id.desc())))


def get_run(db: Session, project: Project, run_id: int) -> AgentRun | None:
    run = db.get(AgentRun, run_id)
    return run if run is not None and run.project_id == project.id else None


def _step_key(db: Session, project: Project, run: AgentRun) -> str:
    try:
        chain = steps(db, project)
    except config.CatalogError:
        return "?"
    return chain[run.step_index].key if run.step_index < len(chain) else "end"


def _enqueue(db: Session, run: AgentRun, project: Project) -> None:
    jobs.enqueue(db, JOB_KIND, {"run_id": run.id}, created_by=run.created_by, project_code=project.code,
                 max_attempts=MAX_ATTEMPTS)


def _deny(db: Session, user: User, project: Project, action: str, reason: str) -> None:
    audit.record(db, actor=user.username, action=action, result="denied", project_code=project.code, reason=reason)
    db.commit()


# ---- 输出解析 ----

_CARD_BLOCK = re.compile(r"```\s*(?:确认卡|confirm)\s*\n(.*?)```", re.S | re.I)
_HEADING = re.compile(r"^##\s+(.+?)\s*#*\s*$", re.M)


def parse_output(text: str, default_title: str) -> tuple[list[tuple[str, str]], list[dict]]:
    """把模型输出拆成 [(章节标题, 正文)] 和确认卡列表。确认卡块 JSON 不合法时视为格式错误。"""
    cards: list[dict] = []
    for m in _CARD_BLOCK.finditer(text):
        try:
            data = json.loads(m.group(1))
        except ValueError as e:
            raise StepRetry("确认卡格式不对") from e
        cards += [c for c in (data if isinstance(data, list) else [data]) if isinstance(c, dict)]
    body = _CARD_BLOCK.sub("", text).strip()
    heads = list(_HEADING.finditer(body))
    sections: list[tuple[str, str]] = []
    if not heads:
        if body:
            sections.append((default_title, body))
    else:
        for i, h in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
            content = body[h.end():end].strip()
            if content:
                sections.append((h.group(1).strip()[:deliverables.MAX_TITLE], content))
    if not sections:
        raise StepRetry("模型没有给出正文")
    if len(sections) > deliverables.MAX_SECTIONS:
        raise StepRetry("章节过多")
    return sections, cards[:MAX_CARDS]


# ---- 每一步的输入 ----

def _evidence_blocks(db: Session, user: User, agent: str, project: Project) -> list[str]:
    listing = tools.invoke(db, user, agent, "project.evidence", {}, project.code).get("evidences", [])
    parts = []
    for e in listing:
        r = tools.invoke(db, user, agent, "project.evidence", {"code": e["code"], "limit": EVIDENCE_CHARS},
                         project.code)
        text = r.get("text", "")
        more = "（正文较长，已截取前部）" if r.get("next_offset") else ""
        if e.get("kind") == "summary_card":           # 严格保护摘要卡：评估项、数量级、现场证据编号
            extra = "；".join(x for x in (e.get("magnitude") and f"数量级：{e['magnitude']}",
                                         e.get("onsite_refs") and f"现场 {'、'.join(e['onsite_refs'])}") if x)
            parts.append(f"### [{e['code']}] {e['item']}{f'（{extra}）' if extra else ''}\n{text}")
            continue
        role = f"，受访角色：{e['interviewee_role']}" if e.get("interviewee_role") else ""
        parts.append(f"### [{e['code']}] {e['title']}{role}{more}\n{text}")
    return parts


def _evidence_input(db: Session, user: User, project: Project, step: Step,
                    doc: registry.AgentDoc) -> tuple[str, dict]:
    """证据全文不超过上限直接交给本步；超过的按批（每批 ≤ INPUT_CHARS）先让本步 Agent 提炼要点、保留来源编号，
    不再截掉后面的证据（决策记录 2026-11-16）。超过 MAX_CONDENSE 批的部分不附，记在 included 里。"""
    blocks = _evidence_blocks(db, user, step.agent, project)
    stats = {"total": len(blocks), "included": len(blocks), "condensed": False}
    joined = "\n\n".join(blocks)
    if len(joined) <= INPUT_CHARS:
        return joined, stats
    batches: list[list[str]] = [[]]
    for b in blocks:
        if batches[-1] and len("\n\n".join(batches[-1] + [b])) > INPUT_CHARS:
            batches.append([])
        batches[-1].append(b)
    batches = batches[:MAX_CONDENSE]
    stats.update(included=sum(len(x) for x in batches), condensed=True)
    cap = INPUT_CHARS // len(batches)
    points = []
    for batch in batches:
        res = call.call(db, step.agent, f"{CONDENSE_MARK}\n\n{CONDENSE_RULES}\n\n" + injection.as_data("本项目证据", "\n\n".join(batch)),
                        actor=user.username, doc=doc, project=project, level=doc.level)
        points.append(res.completion.text.strip()[:cap])
    left = stats["total"] - stats["included"]
    tail = f"\n\n（另有 {left} 条证据超出本步处理量，未纳入）" if left else ""
    return "（证据较多，以下为分批提炼的要点，编号为原证据编号）\n\n" + "\n\n".join(points) + tail, stats


def _step_inputs(db: Session, project: Project, run: AgentRun, step: Step) -> tuple[str, str]:
    """按配置 inputs 拼这一步的输入材料和检索词（二期 A5：不再按步骤 key 写死）。

    run:<key> 是本次运行里那一步的产出，Dx 是交付件当前版本。第一项是主输入：没有内容本步失败，
    检索词 = 配置的 query + 主输入前 200 字；其余输入没有内容就略过。小标题与一期 3→4→7 的写法一致。
    """
    chain = {s.key: s for s in steps(db, project)}
    drops = customizations.dropped(db, project)        # 五期 A57：整份去掉的交付件下游不引用
    blocks: list[str] = []
    head = ""
    for i, inp in enumerate(x for x in step.inputs if x not in drops):
        if inp.startswith("run:"):
            src = chain.get(inp[4:])
            label = src.name if src else inp[4:]
            text = _last_output(run, inp[4:])
            if not text and i == 0:
                raise StepFailed(f"没有{label}结果")
            title = f"{label}（第 {src.number if src else '?'} 步产出）"
        else:
            d = deliverables.get_deliverable(db, project, inp)
            label = d.title if d else inp
            text = _deliverable_text(db, project, inp)
            if not text and i == 0:
                raise StepFailed(f"{inp} {label}还没有正文")
            title = f"{inp} {label}（当前版本）"
        if i == 0:
            head = text
        if text or i > 0:
            blocks.append(f"# {title}\n\n{text}")
    joined = "\n\n".join(blocks)
    if len(blocks) > 1:
        joined = joined[:INPUT_CHARS * max(2, len(blocks))]
    if step.deliverable == briefing.DELIVERABLE and (pts := briefing.points(db, project)):
        joined = f"{pts}\n\n{joined}"        # 四期 A39：D8 先给真源要点，全文仍作背景
    if pts := briefing.findings_points(db, project, step.deliverable):
        joined = f"{pts}\n\n{joined}"        # 五期 A80：D5 / D6 / D7 以顾问确认后的发现表为准
    if step.deliverable == "D7" and multifile.MEASURE_SOURCE not in drops and (rows := multifile.measure_block(db, project)):
        joined = f"{rows}\n\n{joined}"       # 五期 A68：D6 文件清单成 D7 措施行
    return joined, f"{step.query} {head[:200]}"


def _deliverable_text(db: Session, project: Project, code: str) -> str:
    """平台按发起人的成员身份读交付件当前版本，交给下一步 Agent 作为输入。"""
    d = deliverables.get_deliverable(db, project, code)
    if d is None:
        return ""
    parts = []
    for s in d.sections:
        v = deliverables.get_version(s)
        if v is not None:
            parts.append(f"## {s.title}\n{v.body}")
    return "\n\n".join(parts)[:INPUT_CHARS]


def _resolved_cards(db: Session, run: AgentRun) -> str:
    if not run.card_ids:
        return ""
    cards = db.scalars(select(Confirmation).where(Confirmation.id.in_(run.card_ids),
                                                  Confirmation.status == "resolved").order_by(Confirmation.id))
    lines = [f"- [{c.kind}] {c.title}：{c.resolution}" for c in cards]
    return ("# 顾问已确认事项（必须遵循）\n" + "\n".join(lines)) if lines else ""


def _last_output(run: AgentRun, key: str) -> str:
    for s in reversed(run.steps):
        if s.step == key and s.status == "done":
            return s.output
    return ""


# ---- 执行一步 ----

@jobs.handler(JOB_KIND, model=True)
def _step_job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        run = db.get(AgentRun, int(payload["run_id"]))
        if run is None or run.status not in ("queued", "running"):
            return                                     # 已取消、在等确认卡或已结束：什么也不做
        project = db.get(Project, run.project_id)
        user = db.scalar(select(User).where(User.username == run.created_by))
        member = user is not None and db.scalar(select(ProjectMember).where(
            ProjectMember.project_id == project.id, ProjectMember.user_id == user.id)) is not None
        if _lock(db, run) not in ("queued", "running"):   # 加锁后再看一次：刚被取消的不改回 running
            db.commit()
            return
        if not member or not user.is_active:
            _fail(db, run, project, "发起人已不是项目成员或账号已停用")
            return
        try:
            chain = steps(db, project)
        except config.CatalogError as e:
            _fail(db, run, project, f"服务产品配置有问题：{e}")
            raise jobs.JobError(str(e), retry=False) from e
        if run.step_index >= end_index(db, project, run):   # 已经走完的运行直接结束，不让越界异常逃出去
            run.status, run.waiting_cards = "done", []
            run.updated_at = run.finished_at = utcnow()
            db.commit()
            return
        step = chain[run.step_index]
        run.status, run.updated_at = "running", utcnow()
        db.commit()
        try:
            _execute(db, user, project, run, step)
        except StepCancelled:
            db.rollback()
            audit.record(db, actor="worker", action="run.step", result="allowed", project_code=project.code,
                         run_id=run.id, step=step.key, agent=step.agent, next="cancelled", reason="cancelled")
            db.commit()
        except StepRetry as e:
            db.rollback()
            if ctx.attempt >= MAX_ATTEMPTS:
                _fail(db, run, project, f"第 {step.number} 步 {step.name}：{e}")
                raise jobs.JobError(str(e), retry=False) from e
            _requeue(db, run)
            raise jobs.JobError(str(e)) from e
        except StepFailed as e:
            db.rollback()
            _fail(db, run, project, f"第 {step.number} 步 {step.name}：{e}")
            raise jobs.JobError(str(e), retry=False) from e
        except Exception as e:  # noqa: BLE001  意外错误：按任务重试，到上限时把运行标为失败，不让它停在 running
            db.rollback()
            if ctx.attempt >= MAX_ATTEMPTS:
                _fail(db, run, project, f"第 {step.number} 步 {step.name}：内部错误（{type(e).__name__}）")
                raise jobs.JobError(type(e).__name__, retry=False) from e
            _requeue(db, run)
            raise


def _requeue(db: Session, run: AgentRun) -> None:
    if _lock(db, run) == "running":                     # 已取消的保持已取消
        run.status, run.updated_at = "queued", utcnow()
    db.commit()


def _fail(db: Session, run: AgentRun, project: Project, reason: str) -> None:
    if _lock(db, run) not in ACTIVE:                    # 已取消的保持已取消
        db.commit()
        return
    run.status, run.error, run.waiting_cards = "failed", reason[:200], []
    run.updated_at = run.finished_at = utcnow()
    audit.record(db, actor="worker", action="run.failed", result="error", project_code=project.code,
                 run_id=run.id, step=_step_key(db, project, run), error=reason[:200])
    db.commit()
    from . import loops

    loops.on_run_failed(db, run, project, reason)        # 四期 A31③：重试用尽仍失败，同因合一张系统卡


def _execute(db: Session, user: User, project: Project, run: AgentRun, step: Step) -> None:
    try:
        doc = runtime.ready_doc(db, step.agent)
        card = runtime.project_card(db, user, step.agent, project.code)
    except runtime.AgentNotReady as e:
        raise StepFailed("Agent 暂不可用") from e
    except tools.ToolError as e:
        raise StepFailed(f"读项目卡被拒绝（{e.status}）") from e
    if step.deliverable and multifile.applies(db, project, step.deliverable):   # 五期 A61：多文件交付件逐份起草
        _delegate_files(db, user, project, run, step, doc.version)
        return

    record = AgentRunStep(run_id=run.id, step=step.key, agent_code=step.agent, status="done", started_at=utcnow(),
                          prompt_version=doc.version, refs={})
    try:
        if "evidence" in step.inputs:
            material, record.refs["evidence"] = _evidence_input(db, user, project, step, doc)
            answers = briefing.answer_points(db, project) if step.deliverable == "D3" else ""   # 五期 A80：答案池进 D3
            if not material and not answers:
                _ask_for_evidence(db, user, project, run, step, record)
                return
            inputs = "\n\n".join(x for x in (
                answers, f"# 本项目证据\n\n{injection.as_data('本项目证据', material)}" if material else "") if x)
            query = step.query
        else:
            inputs, query = _step_inputs(db, project, run, step)
        kb_block, refs = knowledge.retrieve(db, user, step.agent, project, query)
        asm = slots.assemble(db, user, step.agent, project, step.slots) if step.slots else None
        if asm is not None:
            if asm.missing_required and not _answered(db, run, _missing_title(step, asm.missing_required)):
                _ask_for_knowledge(db, user, project, run, step, record, asm)
                return
            kb_block = "\n\n".join(x for x in (kb_block, asm.block) if x)
            known = {r["doc_id"] for r in refs}
            refs = [*refs, *(r for r in asm.refs if r["doc_id"] not in known)]
            record.refs["slots"] = asm.report
    except tools.ToolError as e:
        raise StepFailed(f"工具调用被拒绝（{e.status}）") from e
    except gateway.BlockedError as e:                   # 证据提炼
        raise StepFailed("证据提炼输入命中机密级内容，未发往模型") from e
    except gateway.ExternalModelForbidden as e:
        raise StepFailed("当前配置不允许把本项目发往外部模型") from e
    except gateway.GatewayError as e:
        raise StepRetry(f"模型暂不可用（{e}）") from e

    kb_block = injection.as_data("检索到的知识库内容", kb_block)    # 四期 A31①：资料与检索内容当数据，不当指令
    target = deliverables.get_deliverable(db, project, step.deliverable) if step.deliverable else None
    base = {s.seq: s.current_version for s in target.sections} if target else {}   # A31④：起草前的版本号
    confirmed = _resolved_cards(db, run)
    strict = STRICT_RULES if project.tier == "strict" else ""
    custom = customizations.prompt_block(db, project, step.deliverable or None)   # 四期 A30
    terms = consistency.prompt_block(db, project, step.deliverable or None)     # 五期 A62 术语表与关键数字表
    known = profile.prompt_block(db, project, step.deliverable or None)            # 五期 A56 只有你知道的
    message = "\n\n".join(x for x in (step.instruction, OUTPUT_RULES, strict, confirmed, custom, known, terms,
                                    revision_features.prompt_hint(db, step.deliverable, configs.product(db, project)), inputs) if x)   # A35② F4 学习
    try:
        c = call.call(db, step.agent, message, actor=user.username, doc=doc, project=project, level=doc.level,
                      system=runtime.system_prompt(doc, card, kb_block)).completion
    except gateway.BlockedError as e:
        _usage(db, user, project, doc.level, step, "blocked")
        raise StepFailed("输入命中机密级内容，未发往模型") from e
    except gateway.ExternalModelForbidden as e:
        raise StepFailed("当前配置不允许把本项目发往外部模型") from e
    except gateway.GatewayError as e:
        raise StepRetry(f"模型暂不可用（{e}）") from e
    if c.demo:
        raise StepFailed("未配置大模型，交付链不能运行")
    if (hit := guard.check(c.text)).blocked:                 # #693：报类别不报原文
        raise StepFailed(f"模型输出命中机密级内容（{hit.labels()}），未保存")
    default_title = deliverables.get_deliverable(db, project, step.deliverable).title if step.deliverable else step.name
    sections, cards = parse_output(c.text, default_title)
    db.refresh(run)                                     # 模型调用期间可能被取消：取消了就什么也不写
    if run.status != "running":
        raise StepCancelled()

    record.model, record.prompt_tokens, record.completion_tokens = c.model[:64], c.prompt_tokens, c.completion_tokens
    record.refs = {**record.refs, "kb_refs": len(refs)}
    try:
        if step.deliverable:
            record.refs.update(_write_deliverable(db, user, project, step, sections, base))
        else:
            record.output = "\n\n".join(f"## {t}\n{b}" for t, b in sections)
            if step.agent == assessment.GAP_AGENT:            # 三期 F1：差距分析表同步成发现
                findings.sync_from_gap(db, project, record.output, step.agent, run.id)
        card_ids = _send_cards(db, user, project, run, step, cards)
        if step.agent == assessment.GAP_AGENT:                # 四期 D4：确认发现表检查点
            card_ids += _ask_to_confirm_findings(db, user, project, run, step, card_ids)
    except tools.ToolError as e:
        raise StepFailed(f"写入被拒绝（{e.status}）") from e
    record.refs["cards"] = card_ids
    record.finished_at = utcnow()
    db.add(record)
    if _lock(db, run) != "running":                     # 写入期间被取消：本步记录留下，运行保持已取消
        record.status = "cancelled"
        audit.record(db, actor="worker", action="run.step", result="allowed", project_code=project.code,
                     run_id=run.id, step=step.key, agent=step.agent, sections=len(sections), cards=len(card_ids),
                     next="cancelled", reason="cancelled")
        db.commit()
        return
    _advance(db, project, run, card_ids)
    audit.record(db, actor="worker", action="run.step", result="allowed", project_code=project.code, run_id=run.id,
                 step=step.key, agent=step.agent, sections=len(sections), length=len(c.text), cards=len(card_ids),
                 prompt_tokens=c.prompt_tokens, completion_tokens=c.completion_tokens, next=run.status)
    db.commit()
    _continue(db, project, run)


def _advance(db: Session, project: Project, run: AgentRun, card_ids: list[int]) -> None:
    run.card_ids = [*run.card_ids, *card_ids]
    run.step_index += 1
    open_ids = [i for i in card_ids if db.get(Confirmation, i).status == "open"]
    if open_ids:
        run.status, run.waiting_cards = "waiting", open_ids
    elif run.step_index >= end_index(db, project, run):
        run.status, run.finished_at = "done", utcnow()
    else:
        run.status = "queued"
    run.updated_at = utcnow()


def _continue(db: Session, project: Project, run: AgentRun) -> None:
    if run.status == "queued":
        _enqueue(db, run, project)
    elif run.status == "done":
        _after_done(db, run)


def _delegate_files(db: Session, user: User, project: Project, run: AgentRun, step: Step, prompt_version: str) -> None:
    """五期 A61：多文件交付件（产品配置 per: document 且有文件基线）交给 multifile 按清单逐份起草，本步不调模型；
    每份文件一个后台任务，全部起草完由 multifile 做跨文件核对、排评审。交付链直接进下一步。"""
    inputs, _ = _step_inputs(db, project, run, step)
    try:
        out = multifile.start(db, user, project, step.deliverable, run=run, extra_d5=inputs)
    except multifile.FilesError as e:
        raise StepFailed(e.detail) from e
    except tools.ToolError as e:
        raise StepFailed(f"写入被拒绝（{e.status}）") from e
    record = AgentRunStep(run_id=run.id, step=step.key, agent_code=step.agent, status="done", started_at=utcnow(),
                          prompt_version=prompt_version, finished_at=utcnow(),
                          refs={"deliverable": step.deliverable, "files": out["files"], "cards": []})
    db.add(record)
    if _lock(db, run) != "running":
        record.status = "cancelled"
        db.commit()
        return
    _advance(db, project, run, [])
    audit.record(db, actor="worker", action="run.step", result="allowed", project_code=project.code, run_id=run.id,
                 step=step.key, agent=step.agent, files=out["files"], next=run.status)
    db.commit()
    _continue(db, project, run)


def _after_done(db: Session, run: AgentRun) -> None:
    """交付链结束：按平台规则给写好的交付件排质量评审（C5 P8）；出错不影响运行结果。"""
    from . import autoflow

    try:
        autoflow.after_run(db, run)
    except Exception:  # noqa: BLE001
        db.rollback()


def _usage(db: Session, user: User, project: Project, level: str, step: Step, status: str) -> None:
    usage.record(db, username=user.username, project_code=project.code, level=level, model="", status=status,
                 stream=False, agent_code=step.agent)


def _ask_for_evidence(db: Session, user: User, project: Project, run: AgentRun, step: Step,
                      record: AgentRunStep) -> None:
    """没有任何证据：发“证据不足”卡，停在本步；顾问补了证据、处理卡后重跑本步。"""
    db.refresh(run)
    if run.status != "running":
        raise StepCancelled()
    r = tools.invoke(db, user, step.agent, "confirm.create", {
        "kind": "证据不足", "title": f"本项目还没有可用的摘要卡，无法整理 {step.deliverable} 事实清单" if project.tier == "strict"
        else f"本项目还没有访谈纪要或客户资料，无法整理 {step.deliverable} 事实清单",
        "options": ["A 已补充访谈纪要或资料，继续整理", "B 暂停交付链"], "recommendation": "A",
        "reason": "第 3 步只能根据本项目证据整理事实，不能推测现状",
        "impact": "选 A 后平台重新读取证据再整理；仍没有证据会再次停下", "deliverable": step.deliverable}, project.code)
    record.status, record.refs, record.finished_at = "waiting", {"cards": [r["id"]]}, utcnow()
    db.add(record)
    if _lock(db, run) != "running":
        record.status = "cancelled"
        db.commit()
        return
    run.card_ids = [*run.card_ids, r["id"]]
    run.status, run.waiting_cards, run.updated_at = "waiting", [r["id"]], utcnow()
    audit.record(db, actor="worker", action="run.step", result="allowed", project_code=project.code, run_id=run.id,
                 step=step.key, agent=step.agent, cards=1, next="waiting", reason="no_evidence")
    db.commit()


def _ask_to_confirm_findings(db: Session, user: User, project: Project, run: AgentRun, step: Step,
                             sent: list[int]) -> list[int]:
    """四期 D4（负责人 2026-11-25）：差距分析同步出草稿发现时发“发现表确认”卡，运行停在下一步之前，
    顾问确认发现表后才起草 D4 等后续交付件。没有草稿发现、或这是最后一步时不发卡。"""
    drafts = sum(f.status == "draft" for f in findings.list_for_project(db, project))
    chain = steps(db, project)
    if not drafts or run.step_index + 1 >= len(chain):
        return []
    nxt = chain[run.step_index + 1]
    r = tools.invoke(db, user, step.agent, "confirm.create", {
        "kind": FINDINGS_KIND,
        "title": f"请确认发现表：差距分析得出 {drafts} 条待确认发现，确认后再起草第 {nxt.number} 步{nxt.name}",
        "options": ["A 确认发现表：草稿发现按 Agent 初判转为已确认，继续起草", "B 取消本次运行：先补证据或调整后重新发起"],
        "recommendation": "A", "reason": "后续交付件的结论只能来自顾问确认过的发现",
        "impact": "选 A 或写下修改意见后继续，意见作为顾问已确认事项交给后续步骤；选 B 本次运行取消，发现保持草稿"},
        project.code)
    return [] if r["id"] in sent else [r["id"]]


def _write_deliverable(db: Session, user: User, project: Project, step: Step,
                       sections: list[tuple[str, str]], base: dict[int, int] | None = None) -> dict:
    """先写大纲再写各章（经 doc.generate）。已有正文的多余章节保留在大纲末尾（不能删有正文的章）；
    与当前版本相同的章不重复写。四期 A31④：起草期间顾问手改过的章（base 之后有人工版本）不覆盖，发修订冲突卡。"""
    from . import loops

    d = deliverables.require_deliverable(db, project, step.deliverable)
    titles = [t for t, _ in sections]
    kept = [s.title for s in d.sections if s.seq > len(titles) and s.current_version]
    tools.invoke(db, user, step.agent, "doc.generate",
                 {"action": "outline", "deliverable": step.deliverable, "sections": titles + kept}, project.code)
    db.refresh(d)
    versions, conflicts = {}, []
    for seq, (_, body) in enumerate(sections, 1):
        s = deliverables.require_section(d, seq)
        if base and seq in base and loops.human_edits_since(s, base[seq]):
            loops.conflict_card(db, project, d, s, base[seq], body, user.username, f"交付链第 {step.number} 步")
            conflicts.append(seq)
            continue
        current = deliverables.get_version(s)
        if current is not None and current.body.strip() == body.strip():
            versions[seq] = current.version
            continue
        r = tools.invoke(db, user, step.agent, "doc.generate",
                         {"action": "write", "deliverable": step.deliverable, "section": seq, "body": body,
                          "note": f"交付链第 {step.number} 步 {step.name}"}, project.code)
        versions[seq] = r["version"]
    return {"deliverable": step.deliverable, "versions": versions, **({"conflicts": conflicts} if conflicts else {})}


def by_impact(cards: list[dict]) -> list[dict]:
    """卡门禁的类型（影响正文）排在前，同类保持模型给的顺序。"""
    return sorted(cards, key=lambda r: not card_model.gate_of(str(r.get("kind", ""))))


def _send_cards(db: Session, user: User, project: Project, run: AgentRun, step: Step,
                cards: list[dict]) -> list[int]:
    """模型提出的确认卡经 confirm.create 发出；单张卡不合规（422）时跳过，不让整步失败。
    本次运行里顾问已经处理过的同一问题（标题相同）不再发，避免反复停下。"""
    answered = set(db.scalars(select(Confirmation.title).where(
        Confirmation.id.in_(run.card_ids or [-1]), Confirmation.status == "resolved")))
    ids: list[int] = []
    for raw in by_impact(cards):              # 五期 A67：影响大的先发，超上限时被自动处理的是影响小的
        if str(raw.get("title", "")).strip() in answered:
            continue
        args = {k: raw.get(k) for k in ("kind", "title", "options", "recommendation", "reason", "impact")
                if raw.get(k) is not None}
        if step.deliverable:
            args["deliverable"] = step.deliverable
        try:
            r = tools.invoke(db, user, step.agent, "confirm.create", args, project.code)
        except tools.ToolError as e:
            if e.status == 422:
                continue
            raise
        if r["id"] not in ids:
            ids.append(r["id"])
    return ids
