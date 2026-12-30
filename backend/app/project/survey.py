"""四期 E2①：调研助手平台侧规则（表见 app/models/survey.py，迁移 0056）。

- 题库：E1 题库文件导入（knowledge/question_bank/*.yaml 格式；正文由线 2 出、在资料仓），按题号增改；
  封闭题选项锚定可观察状态，X 保留给“不清楚”；评分等级、锚点不入库、不进调研包；题面和选项过 guard；problem 题停用。
- 选题：启用的题里产品代码对上项目服务产品，按题号排序；项目行业有变体时换成行业题面。
- 调研包：JSON（项目号、档位、题目），包哈希 = 去掉 pack_hash 后规范化 JSON 的 SHA-256；
  标准保护带画像（服务产品、行业），严格保护不带任何客户信息字段。
- 回传：核对包哈希、题号属于本包、选项合法；任何一条不过整批拒收（不落库）。
  封闭题程序直转“待确认事实”，“不清楚”只给题目计数；开放题过 guard，严格保护还须有有效客户同意、
  按摘要卡规则检查（受访角色同样检查）。同一题不同角色答案不一致标“矛盾”。
- 确认单：确认一条事实只记确认人角色；同题其他条转“被取代”，矛盾解除。
- 答案池（四期 E3①，迁移 0057）：每条答案记来源渠道（资料预填 / 客户自评包 / 现场题卡 / 开放讨论）和可信度来源
  （现场证据 > 客户资料 > 现场口述 > 客户自评）。自动确认只在：非关键控制项、同题无矛盾、有高可信来源（客户资料或现场证据）；
  取可信度最高的一条为 auto，其余一致的转“被取代”。只有客户自评或现场口述的、矛盾的、关键控制项的留给人。
  已自动确认的题来了不一致答案 → 退回待确认并标矛盾。自动确认按 spot_rate() 比例进抽检队列，抽检不通过退回人工。
- 资料预填候选（五期 A81）：资料导入后按题的 prefill.source 关键词对证据标题，生成 fact_status=prefill 的候选
  （记证据编号、不填选项）；不进自动确认、不能直接确认，按证据回传资料预填渠道答案后让位；改了已定事实时 D3 标“需更新”。
- 题的议程信息（四期 E3③，不加列）：受访角色 respondent_roles、控制域 domain、获取渠道 channel（C21）、可预填资料来源
  prefill 存在 variants 的保留键 _meta 里（question_meta 读），不进调研包；现场议程与证据不足分流见 app/project/agenda.py，
  每次回传导入后自动分流。
审计只记计数、包号、哈希和答案编号，不记答案原文。
"""
import hashlib
import json
import logging
import random
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.yamlx import yaml_load

from ..agents.knowledge import product_code
from ..core import audit
from ..core.config import get_settings
from ..core.db import utcnow
from ..models import Project, User
from ..models.survey import (
    D2Basis,
    SelfEvalPack,
    SurveyAnswer,
    SurveyPack,
    SurveyQuestion,
)
from ..services import guard
from . import cards
from ..core.errors import ServiceError

logger = logging.getLogger(__name__)
QID_RE = re.compile(r"[A-Z]{2,8}-[A-Z]{2,8}-\d{3}")
UNCLEAR = "X"                     # E1 题库约定：选项 X = 不清楚，平台加进调研包、只计数不成事实
UNCLEAR_OPTION = {"key": UNCLEAR, "label": "不清楚"}
INDUSTRY_CODES = {"BANK": "银行", "POWER": "电力"}   # E1 行业变体代码 → 项目行业
KINDS = ("closed", "open")
MAX_RESPONSES = 50
PACK_VERSION = 1
# 答案池：渠道 → 允许的可信度来源（第一个是默认）；可信度数值越大越可信
CHANNELS = {"prefill": ("document",), "self_assess": ("self",), "onsite": ("oral", "evidence"),
            "discussion": ("oral",)}
CREDIBILITY = {"evidence": 4, "document": 3, "oral": 2, "self": 1, "extract": 1}   # extract：A108 Agent 资料抽取，待核对
HIGH_SOURCES = {"evidence", "document"}
META = "_meta"                    # variants 里的保留键：题的议程信息（E3③），行业名不会是它
BANK_CHANNELS = ("prefill", "self", "onsite", "discussion")   # C21 题库 channel 取值
# 五期 A81（审计第三节第 15 条）：资料导入后按题库 prefill.source 关键词对证据标题，生成待核对的资料预填候选
PREFILL_STATUS = "prefill"        # 资料可答、待按证据核对作答；不进自动确认、不算事实、不能直接确认
PREFILL_ROLE = "资料预填"
PREFILL_KEYWORDS: dict[str, tuple[str, ...]] = {
    "policy_docs": ("制度", "办法", "规范", "规定", "策略", "细则", "流程"),
    "org_chart": ("组织", "架构图", "职责", "岗位", "编制"),
    "incident_record": ("事件", "应急", "处置记录", "复盘"),
    "siem_stats": ("SIEM", "告警", "日志", "态势"),
    "prior_report": ("报告", "评估", "审计", "测评"),
    "runbooks": ("手册", "预案", "剧本", "作业指导"),
    "data_inventory": ("数据清单", "数据目录", "数据资产"),
    "asset_list": ("资产清单", "资产台账", "资产"),
    "ticket_export": ("工单",),
    "risk_register": ("风险登记", "风险清单", "风险台账"),
    "self_assessment": ("自评",),
}


class SurveyError(ServiceError, ValueError):
    pass


@dataclass
class AnswerIn:
    qid: str
    value: str = ""
    text: str = ""
    source: str = ""


@dataclass
class ResponseIn:
    respondent_role: str
    answers: list[AnswerIn]


# ---------- 题库 ----------

def _validate(q: dict) -> dict:
    """E1 题库格式（knowledge/question_bank/*.yaml）→ 入库字段。评分等级、锚点、预填来源是内部用的，不入调研包。"""
    qid = str(q.get("id", "")).strip()
    if not QID_RE.fullmatch(qid):
        raise SurveyError(422, f"题号格式不对：{qid[:32]}（应为 产品-域-序号，如 SOC-ORG-001）")
    kind = q.get("kind")
    if kind not in KINDS:
        raise SurveyError(422, f"{qid} 题型只能是 closed 或 open")
    controls = [str(c) for c in q.get("control_ids") or []]
    text, product = str(q.get("stem", "")).strip(), str(q.get("product", "")).strip()
    if not controls or not text or not product:
        raise SurveyError(422, f"{qid} 缺控制项、题面或产品")
    options: list[dict] = []
    if kind == "closed":
        raw = [(str(o.get("key", "")).strip(), str(o.get("text", "")).strip()) for o in q.get("options") or []]
        options = [{"key": k, "label": t} for k, t in raw if k != UNCLEAR]
        if len(options) < 2:
            raise SurveyError(422, f"{qid} 封闭题至少两个选项")
        keys = [o["key"] for o in options]
        if len(set(keys)) != len(keys) or not all(re.fullmatch(r"[A-W]", k) for k in keys):
            raise SurveyError(422, f"{qid} 选项键须唯一的大写字母（X 保留给“不清楚”）")
        if not all(o["label"] for o in options):
            raise SurveyError(422, f"{qid} 选项须写可观察状态")
    variants = {}
    for v in q.get("industry_variants") or []:
        name = INDUSTRY_CODES.get(str(v.get("industry", "")))
        if name is None or not str(v.get("stem", "")).strip():
            raise SurveyError(422, f"{qid} 行业变体的行业代码不认识或缺题面")
        variants[name] = str(v["stem"]).strip()
    roles = [str(r).strip()[:32] for r in q.get("respondent_roles") or [] if str(r).strip()]
    channel = str(q.get("channel", "") or "").strip()
    if channel and channel not in BANK_CHANNELS:
        raise SurveyError(422, f"{qid} 获取渠道只能是 " + " / ".join(BANK_CHANNELS))
    prefill = [str(x.get("source", "")).strip() for x in q.get("prefill") or [] if isinstance(x, dict)]
    if guard.check("\n".join([text, *variants.values(), *(o["label"] for o in options), *roles])).blocked:
        raise SurveyError(422, f"{qid} 题面、选项或受访角色含机密级内容")
    checkpoints = [str(c).strip()[:48] for c in q.get("checkpoints") or [] if str(c).strip()]   # #1751 产品页题库覆盖率
    raw_tips = q.get("observe_tips") or []
    if not isinstance(raw_tips, list):
        raise SurveyError(422, f"{qid} observe_tips 应为列表（最多两行：看什么、常见坑）")
    tips = [str(t).strip()[:60] for t in raw_tips if str(t).strip()][:2]   # #2441 产品页观察“两行提示”
    if tips and guard.check("\n".join(tips)).blocked:
        raise SurveyError(422, f"{qid} 观察提示含机密级内容")
    meta = {"roles": roles, "domain": str(q.get("domain", "") or "").strip(), "channel": channel,
            "prefill": [x for x in prefill if x], **({"checkpoints": checkpoints} if checkpoints else {}),
            **({"tips": tips} if tips else {})}
    if any(meta.values()):
        variants[META] = meta
    return {"qid": qid, "control": ",".join(controls)[:64], "kind": kind, "text": text, "options": options,
            "products": [product], "industries": [], "variants": variants,
            "enabled": not q.get("problem", False), "key_control": bool(q.get("key_control", False))}


def import_bank(db: Session, questions: list[dict]) -> tuple[int, int]:
    """整批校验后按题号增改，返回（新增, 更新）。任何一题不过整批不改。"""
    clean = [_validate(q) for q in questions]
    added = updated = 0
    for q in clean:
        row = db.scalar(select(SurveyQuestion).where(SurveyQuestion.qid == q["qid"]))
        if row is None:
            db.add(SurveyQuestion(**q, updated_at=utcnow()))
            added += 1
        else:
            for k, v in q.items():
                setattr(row, k, v)
            row.updated_at = utcnow()
            updated += 1
    db.commit()
    audit.record(db, actor="cli", action="survey.bank_import", result="ok", added=added, updated=updated)
    return added, updated


def load_bank_file(path: Path) -> list[dict]:
    """读一个 E1 题库文件，返回原始题目（导入时再校验）。"""
    data = yaml_load(Path(path).read_text(encoding="utf-8")) or {}
    questions = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(questions, list):
        raise SurveyError(422, "题库文件应有 questions 列表（E1 题库格式）")
    return questions


def question_meta(q: SurveyQuestion) -> dict:
    """题的议程信息（受访角色、控制域、获取渠道、可预填资料来源）；老题库导入的为空。"""
    meta = (q.variants or {}).get(META)
    return meta if isinstance(meta, dict) else {}


def project_product(db: Session, project: Project) -> str:
    """项目的产品代号：按服务产品名推；推不出（如 ISO）时用配置快照里同名产品的代号。

    只认产品名与服务名一致的快照：启动补建的快照一律按 SOC，不能拿来给对不上题库的服务选题。
    """
    code = product_code(project.service)
    if code:
        return code
    from . import configs
    if configs._row(db, project) is None:
        return ""
    info = configs.info(db, project)
    return info["product"] if info.get("product_name") == project.service else ""


def select_questions(db: Session, project: Project) -> list[SurveyQuestion]:
    """按项目画像选题：产品对上（配置快照的产品代号，没有快照按服务产品名推），行业由题目的行业变体换题面；
    评估域按范围收窄（五期 A77）。"""
    product = project_product(db, project)
    rows = db.scalars(select(SurveyQuestion).where(SurveyQuestion.enabled.is_(True)).order_by(SurveyQuestion.qid))
    qs = [q for q in rows if product in q.products and (not q.industries or project.industry in q.industries)]
    # 五期 A77：按范围与不包含项去掉不评估的域（D1 已签以 D1 为准，否则用要点卡；见 d2pack.scope）；
    # 范围写法把所有题都排除时不收窄，免得调研包出不来
    from .d2pack import excluded_domains
    out = excluded_domains(db, project, {question_meta(q).get("domain") or "" for q in qs})
    return [q for q in qs if (question_meta(q).get("domain") or "") not in out] or qs


# ---------- 调研包 ----------

def pack_hash(payload: dict) -> str:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def question_json(q: SurveyQuestion, industry: str = "") -> dict:
    text = (q.variants or {}).get(industry, q.text) if industry != META else q.text
    out: dict = {"qid": q.qid, "control": q.control, "kind": q.kind, "text": text}
    if q.kind == "closed":
        out["options"] = [*q.options, UNCLEAR_OPTION]
    return out


def _payload(project: Project, code: str, questions: list[SurveyQuestion]) -> dict:
    payload: dict = {"version": PACK_VERSION, "project": project.code, "code": code, "tier": project.tier,
                     "questions": [question_json(q, project.industry) for q in questions]}
    if project.tier != "strict":
        payload["profile"] = {"service": project.service, "industry": project.industry}
    return payload


def _no_question_reason(db: Session, project: Project) -> str:
    """选不到题时说清是题库没导入，还是本项目服务产品不在题库覆盖范围内。"""
    have = sorted({p for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.enabled.is_(True)))
                   for p in q.products})
    if not have:
        return "调研题库为空：请先导入题库（survey-import；试用机由 scripts/kb_acquire_sync.sh 定时导入）"
    return f"题库里没有本项目服务产品（{project.service}）的题目，现有题库覆盖：{'、'.join(have)}"


def build_pack(db: Session, user: User, project: Project) -> dict:
    questions = select_questions(db, project)
    if not questions:
        raise SurveyError(422, _no_question_reason(db, project))
    cards._lock(db, project)
    n = db.scalar(select(func.count()).select_from(SurveyPack).where(SurveyPack.project_id == project.id)) or 0
    code = f"P-{n + 1:02d}"
    payload = _payload(project, code, questions)
    h = pack_hash(payload)
    db.add(SurveyPack(project_id=project.id, code=code, pack_hash=h, tier=project.tier,
                      qids=[q.qid for q in questions], created_by=user.username))
    db.commit()
    audit.record(db, actor=user.username, action="survey.pack", result="ok", project_code=project.code,
                 pack=code, pack_hash=h, questions=len(questions))
    return {**payload, "pack_hash": h}


def pack_payload(db: Session, project: Project, pack: SurveyPack) -> dict:
    """已生成的包按存的题号重建（五期 A59 调研助手取已发布 D2 那一包）；包哈希用生成时存的。"""
    qs = {q.qid: q for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.qid.in_(list(pack.qids))))}
    return {**_payload(project, pack.code, [qs[x] for x in pack.qids if x in qs]), "pack_hash": pack.pack_hash}


def list_packs(db: Session, project: Project) -> list[SurveyPack]:
    return list(db.scalars(select(SurveyPack).where(SurveyPack.project_id == project.id).order_by(SurveyPack.id)))


# ---------- 回传 ----------

def _reject(db: Session, user: User, project: Project, reason: str, detail: str) -> SurveyError:
    audit.record(db, actor=user.username, action="survey.results", result="blocked", project_code=project.code,
                 reason=reason)
    return SurveyError(422, detail)


def _check_text(db: Session, user: User, project: Project, text: str, what: str) -> None:
    if guard.check(text).blocked:
        raise _reject(db, user, project, "confidential", f"{what}含机密级内容，整批未收")
    if project.tier == "strict":
        problems = cards.card_problems(text)
        if problems:
            raise _reject(db, user, project, "card_rules",
                          f"严格保护只收摘要卡格式：{what}命中 " + "、".join(problems) + "，整批未收")


def _flag_conflicts(db: Session, project: Project) -> int:
    rows = list(db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id,
                                                      SurveyAnswer.fact_status.in_(("pending", "auto")))))
    by_q: dict[str, list[SurveyAnswer]] = {}
    for a in rows:
        by_q.setdefault(a.qid, []).append(a)
    conflicts = 0
    for group in by_q.values():
        clash = len({a.value for a in group}) > 1 and len({(a.respondent_role, a.channel) for a in group}) > 1
        for a in group:
            a.conflict = clash
            if clash and a.fact_status == "auto":          # 自动确认后来了不一致答案：退回人工
                a.fact_status, a.spot_check = "pending", ""
        conflicts += clash
    return conflicts


def spot_rate(db: Session, project: Project | None) -> float:
    """自动确认进抽检队列的比例。F5（#473）自适应调比替换这里，调用方不变；五期 B32 按事实确认类的专家校准结论调。"""
    from ..services import calibration
    return calibration.adjust(db, "fact", get_settings().survey_spot_rate)


def _auto_confirm(db: Session, user: User, project: Project) -> int:
    """按答案池规则自动确认，返回本次新自动确认的题数；审计只记题号、答案编号和抽检数。"""
    rows = list(db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id,
                                                      SurveyAnswer.kind == "closed",
                                                      SurveyAnswer.fact_status.in_(("pending", "auto")))
                           .order_by(SurveyAnswer.id)))
    by_q: dict[str, list[SurveyAnswer]] = {}
    for a in rows:
        by_q.setdefault(a.qid, []).append(a)
    key = set(db.scalars(select(SurveyQuestion.qid).where(SurveyQuestion.qid.in_(by_q),
                                                         SurveyQuestion.key_control.is_(True))))
    rate = spot_rate(db, project)
    picked: list[SurveyAnswer] = []
    for qid, group in by_q.items():
        if (qid in key or not {a.source for a in group} & HIGH_SOURCES
                or any(a.conflict or a.spot_check == "failed" for a in group)):   # 抽检不通过的题不再自动确认
            continue
        best = next((a for a in group if a.fact_status == "auto"), None)
        if best is None:
            best = max(group, key=lambda a: CREDIBILITY.get(a.source, 0))
            best.fact_status, best.confirmed_at = "auto", utcnow()
            best.spot_check = "pending" if random.random() < rate else ""
            picked.append(best)
        for a in group:
            if a is not best:
                a.fact_status = "superseded"
    if picked:
        db.flush()
        audit.record(db, actor=user.username, action="survey.auto_confirm", result="ok", project_code=project.code,
                     answer_ids=[a.id for a in picked], qids=[a.qid for a in picked],
                     sampled=sum(a.spot_check == "pending" for a in picked))
    return len(picked)


def import_results(db: Session, user: User, project: Project, pack_code: str, given_hash: str,
                   responses: list[ResponseIn], channel: str = "onsite",
                   on_rows: Callable[[list[SurveyAnswer], list[str]], None] | None = None) -> dict:
    """on_rows(新答案, “不清楚”题号)：校验全过、答案落库后在同一事务里调用（E3② 自评包记导入的答案编号）。"""
    from .evidence import _require_auth
    _require_auth(db, user, project, "survey.results", SurveyError)     # 五期 A79 授权不先行（含严格保护）
    pack = db.scalar(select(SurveyPack).where(SurveyPack.project_id == project.id, SurveyPack.code == pack_code))
    if pack is None:
        raise SurveyError(404, "调研包不存在")
    if given_hash != pack.pack_hash:
        raise _reject(db, user, project, "hash_mismatch", "调研包哈希不符：回传的不是本平台下发的这份包")
    if channel not in CHANNELS:
        raise SurveyError(422, "来源渠道只能是 prefill / self_assess / onsite / discussion")
    if not responses or len(responses) > MAX_RESPONSES:
        raise SurveyError(422, f"回传须有 1～{MAX_RESPONSES} 份答卷")
    if project.tier == "strict" and cards.active_consent(db, project) is None:
        raise _reject(db, user, project, "no_consent", "严格保护须先登记客户书面同意，才能接收调研摘要")
    qs = {q.qid: q for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.qid.in_(pack.qids)))}
    rows: list[SurveyAnswer] = []
    unclear: list[str] = []
    for r in responses:
        role = r.respondent_role.strip()
        if not role or len(role) > 32:
            raise SurveyError(422, "受访角色必填，不超过 32 字（写角色不写姓名）")
        _check_text(db, user, project, role, "受访角色")
        for a in r.answers:
            q = qs.get(a.qid)
            if q is None:
                raise _reject(db, user, project, "unknown_question", f"{a.qid[:32]} 不在本调研包里")
            source = a.source or CHANNELS[channel][0]
            if source not in CHANNELS[channel]:
                raise SurveyError(422, f"渠道 {channel} 的来源只能是 " + " / ".join(CHANNELS[channel]))
            base = {"project_id": project.id, "pack_id": pack.id, "qid": q.qid, "control": q.control,
                    "respondent_role": role, "kind": q.kind, "channel": channel, "source": source}
            if q.kind == "closed":
                if a.value == UNCLEAR:
                    unclear.append(q.qid)
                    continue
                if a.value not in {o["key"] for o in q.options}:
                    raise _reject(db, user, project, "bad_option", f"{q.qid} 的选项 {a.value[:8]} 不存在")
                rows.append(SurveyAnswer(**base, value=a.value, fact_status="pending"))
            else:
                text = a.text.strip()
                if not text:
                    continue
                _check_text(db, user, project, text, f"{q.qid} 的回答")
                rows.append(SurveyAnswer(**base, text=text[:4000]))
    db.add_all(rows)
    if channel == "prefill":                       # A81：按证据回传了答案，同题的预填候选让位
        answered = {a.qid for a in rows} | set(unclear)
        for c in db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id,
                                                       SurveyAnswer.fact_status == PREFILL_STATUS)):
            if c.qid in answered:
                c.fact_status = "superseded"
    for qid in unclear:
        qs[qid].unclear_count += 1
    pack.returned += 1
    db.flush()
    if on_rows is not None:
        on_rows(rows, unclear)
    conflicts = _flag_conflicts(db, project)
    auto = _auto_confirm(db, user, project)
    db.commit()
    out = {"facts": sum(a.kind == "closed" for a in rows), "unclear": len(unclear),
           "open": sum(a.kind == "open" for a in rows), "conflicts": conflicts, "auto_confirmed": auto}
    audit.record(db, actor=user.username, action="survey.results", result="ok", project_code=project.code,
                 pack=pack.code, pack_hash=pack.pack_hash, responses=len(responses), channel=channel, **out)
    from . import agenda  # 议程依赖本模块，延迟导入

    plan = agenda.route(db, user, project)
    from . import collect_summary  # 六期 E4：问卷回流后按规则生成追问
    try:                                   # 导入已提交；追问刷新失败不影响导入结果，只记异常类型（不记原文）
        collect_summary.refresh_survey_asks(db, user, project)
    except Exception as e:  # noqa: BLE001
        db.rollback()
        logger.warning("survey ask refresh failed project=%s err=%s", project.code, type(e).__name__)
    return {**out, "requests": plan["counts"]["requests"], "to_manual": plan["counts"]["manual"]}


def prefill_from_evidence(db: Session, user: User, project: Project, ev_code: str, title: str) -> int:
    """五期 A81：资料导入后，按最近一次调研包里各题的 prefill.source 关键词对证据标题，生成 channel=prefill 的
    待核对候选（程序规则，不调模型；不填选项，由顾问按证据回传）。同题已有候选只追加证据编号；已定事实的题不再生成。
    只对封闭题（开放题要原话，资料替不了）。返回新生成的候选数。不提交，由调用方提交；审计只记证据编号、题号和计数。"""
    pack = db.scalar(select(SurveyPack).where(SurveyPack.project_id == project.id).order_by(SurveyPack.id.desc()))
    if pack is None or not title:
        return 0
    rows = list(db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id,
                                                      SurveyAnswer.qid.in_(pack.qids))))
    settled = {a.qid for a in rows if a.fact_status in ("confirmed", "auto")}
    open_ = {a.qid: a for a in rows if a.fact_status == PREFILL_STATUS}
    low = title.lower()
    added, touched = 0, []
    for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.qid.in_(pack.qids), SurveyQuestion.kind == "closed")
                        .order_by(SurveyQuestion.qid)):
        sources = question_meta(q).get("prefill") or []
        if q.qid in settled or not any(k.lower() in low for src in sources for k in PREFILL_KEYWORDS.get(src, ())):
            continue
        cur = open_.get(q.qid)
        if cur is not None:
            if ev_code not in cur.text.split("、"):
                cur.text = "、".join([*cur.text.split("、"), ev_code])
        else:
            db.add(SurveyAnswer(project_id=project.id, pack_id=pack.id, qid=q.qid, control=q.control,
                                respondent_role=PREFILL_ROLE, kind=q.kind, value="", text=ev_code,
                                fact_status=PREFILL_STATUS, channel="prefill", source="document"))
            added += 1
        touched.append(q.qid)
    if touched:
        db.flush()
        audit.record(db, actor=user.username, action="survey.prefill_match", result="ok", project_code=project.code,
                     evidence=ev_code, qids=touched, added=added)
    return added


# ---------- 事实确认单 ----------

def list_answers(db: Session, project: Project) -> list[SurveyAnswer]:
    return list(db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id)
                           .order_by(SurveyAnswer.qid, SurveyAnswer.id)))


def option_label(db: Session, qid: str, value: str) -> str:
    q = db.scalar(select(SurveyQuestion).where(SurveyQuestion.qid == qid))
    return next((o["label"] for o in (q.options if q else []) if o["key"] == value), "")


def option_label_domain(db: Session, qid: str, value: str) -> tuple[str, str, list[dict]]:
    """六期 #1180：选项文字与题的控制域（事实清单工作台按控制域分大纲），一次取题；#1186 带本题选项（改事实时选）。"""
    q = db.scalar(select(SurveyQuestion).where(SurveyQuestion.qid == qid))
    if not q:
        return "", "", []
    label = next((o["label"] for o in q.options if o["key"] == value), "") if value else ""
    options = [{"key": o["key"], "label": o["label"]} for o in q.options]
    return label, str(question_meta(q).get("domain") or ""), options


# 六期 #1186：事实被差距分析报告引用（控制项在发现表里）时受影响的章：(章序号, 章名)，对应 structured.TITLES["D4"]
REPORT_SECTIONS = ((2, "发现表"), (5, "分域分析"))
REVISE_CHANNEL = "revise"          # 改事实：新记一条答案并确认，旧答案标已替代（留痕）


def cited_controls(db: Session, project: Project) -> set[str]:
    """被差距分析报告引用的控制项（发现表真源 findings 里的控制项）。"""
    from ..models import Finding  # 延迟导入，免循环
    return {c for c in db.scalars(select(Finding.control_code).where(Finding.project_id == project.id)) if c}


def report_refs(control: str, cited: set[str]) -> list[str]:
    return [f"{seq} {name}" for seq, name in REPORT_SECTIONS] if control and control in cited else []


def _check_role(confirmed_role: str) -> str:
    role = confirmed_role.strip()
    if not role or len(role) > 32 or cards.card_problems(role):
        raise SurveyError(422, "确认人只写角色（如“信息科技部负责人”），不写姓名")
    return role


def get_answer(db: Session, project: Project, answer_id: int) -> SurveyAnswer | None:
    return db.scalar(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id, SurveyAnswer.id == answer_id))


def confirm_fact(db: Session, user: User, project: Project, fact: SurveyAnswer, confirmed_role: str) -> SurveyAnswer:
    if fact.kind != "closed" or fact.fact_status == "superseded":
        raise SurveyError(422, "只有待确认、待补证或已确认的封闭题事实能确认")
    role = _check_role(confirmed_role)
    if fact.fact_status == PREFILL_STATUS or not fact.value:
        raise SurveyError(422, "资料预填候选须按证据回传选项（资料预填渠道）后再确认")
    others = list(db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id,
                                                        SurveyAnswer.qid == fact.qid, SurveyAnswer.kind == "closed",
                                                        SurveyAnswer.id != fact.id)))
    # 五期 A81：改了已定事实（同题已确认 / 自动确认的值不同）→ 依据事实的 D3 标“需更新”
    changed = any(o.fact_status in ("confirmed", "auto") and o.value != fact.value for o in others)
    for o in others:
        o.fact_status, o.conflict = "superseded", False
    fact.fact_status, fact.conflict = "confirmed", False
    if fact.spot_check == "pending":                       # 人工确认后不用再抽检
        fact.spot_check = ""
    fact.confirmed_role, fact.confirmed_at = role, utcnow()
    if changed:
        from . import loops  # loops 依赖链长，延迟导入
        loops.on_upstream_change(db, project, f"事实 {fact.qid} 更正", [("D3", None)])
    db.commit()
    audit.record(db, actor=user.username, action="survey.confirm", result="ok", project_code=project.code,
                 answer_id=fact.id, qid=fact.qid)
    return fact


def revise_fact(db: Session, user: User, project: Project, fact: SurveyAnswer, value: str,
                confirmed_role: str) -> SurveyAnswer:
    """六期 #1186：事实错了只在事实清单改。新记一条 channel=revise 的答案（同题、同受访角色、同来源）并确认，
    旧答案标已替代留痕；被报告引用的控制项把差距分析报告发现表、分域分析两章标“需更新”（差距判定是现算视图，自动重算）；
    同题改了已定事实的由 confirm_fact 标 D3 需更新。客户已确认的事实只读，要改须客户再确认。审计只记编号、题号与章数。"""
    from . import d3_confirm, loops  # 依赖链长，延迟导入
    if fact.kind != "closed" or fact.fact_status not in ("confirmed", "auto", "pending", "evidence"):
        raise SurveyError(422, "只有封闭题的现行事实能改")
    role = _check_role(confirmed_role)
    q = db.scalar(select(SurveyQuestion).where(SurveyQuestion.qid == fact.qid))
    if q is None or value not in {o["key"] for o in q.options}:
        raise SurveyError(422, "改后的事实要从本题选项里选")
    if value == fact.value:
        raise SurveyError(422, "事实没有改动")
    if fact.qid in d3_confirm.client_confirmed(db, project):
        raise SurveyError(409, "客户已确认的事实只读；要改须客户再确认（下一轮客户确认）")
    new = SurveyAnswer(project_id=project.id, pack_id=fact.pack_id, qid=fact.qid, control=fact.control,
                       respondent_role=fact.respondent_role, kind="closed", value=value, text="",
                       fact_status="pending", channel=REVISE_CHANNEL, source=fact.source)
    db.add(new)
    db.flush()
    sections = 0
    if report_refs(fact.control, cited_controls(db, project)):
        sections = loops.on_upstream_change(db, project, f"事实 {fact.qid} 更正",
                                            [("D4", seq) for seq, _ in REPORT_SECTIONS])
    audit.record(db, actor=user.username, action="survey.revise", result="ok", project_code=project.code,
                 answer_id=new.id, replaced=fact.id, qid=fact.qid, report_sections=sections)
    return confirm_fact(db, user, project, new, role)


def need_evidence(db: Session, user: User, project: Project, fact: SurveyAnswer) -> SurveyAnswer:
    """五期 A60：待确认的封闭题事实标“待补证”（向客户要佐证）；补证回来照常 confirm_fact。不卡 D3 签署。"""
    if fact.kind != "closed" or fact.fact_status != "pending":
        raise SurveyError(422, "只有待确认的封闭题事实能标待补证")
    fact.fact_status = "evidence"
    if fact.spot_check == "pending":
        fact.spot_check = ""
    db.commit()
    audit.record(db, actor=user.username, action="survey.need_evidence", result="ok", project_code=project.code,
                 answer_id=fact.id, qid=fact.qid)
    return fact


def evidence_controls(db: Session, project: Project) -> set[str]:
    """还只有待补证事实（同题没有已确认 / 自动确认答案）的控制项；D4 引用到的发现自动标“把握不大”。"""
    rows = db.execute(select(SurveyAnswer.qid, SurveyAnswer.control, SurveyAnswer.fact_status).where(
        SurveyAnswer.project_id == project.id, SurveyAnswer.kind == "closed")).all()
    settled = {q for q, _, s in rows if s in ("confirmed", "auto")}
    return {c for q, c, s in rows if s == "evidence" and q not in settled}


# ---------- 答案池与抽检 ----------

def pool(db: Session, project: Project) -> list[dict]:
    """按题号汇聚答案。题状态：conflict 冲突 > confirmed 人工确认 > auto 自动确认 > pending 待确认；开放题为空。"""
    by_q: dict[str, list[SurveyAnswer]] = {}
    for a in list_answers(db, project):
        by_q.setdefault(a.qid, []).append(a)
    key = set(db.scalars(select(SurveyQuestion.qid).where(SurveyQuestion.qid.in_(by_q),
                                                         SurveyQuestion.key_control.is_(True))))
    out = []
    for qid, group in by_q.items():
        closed = [a for a in group if a.kind == "closed"]
        status = next((s for s in ("conflict", "confirmed", "auto", "pending", "evidence")
                       if any(a.conflict if s == "conflict" else a.fact_status == s for a in closed)), "")
        fact = next((a for a in closed if a.fact_status in ("confirmed", "auto")), None)
        out.append({"qid": qid, "control": group[0].control, "key_control": qid in key, "status": status,
                    "value": fact.value if fact and status != "conflict" else "", "answers": group})
    return out


def spot_queue(db: Session, project: Project) -> list[SurveyAnswer]:
    return list(db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id,
                                                      SurveyAnswer.fact_status == "auto",
                                                      SurveyAnswer.spot_check == "pending")
                           .order_by(SurveyAnswer.qid)))


def spot_verdict(db: Session, user: User, project: Project, fact: SurveyAnswer, passed: bool) -> SurveyAnswer:
    """抽检结论：通过保持自动确认；不通过退回待确认，同题被它取代的答案一并退回，由人确认。"""
    if fact.fact_status != "auto" or fact.spot_check != "pending":
        raise SurveyError(422, "只有待抽检的自动确认事实能下抽检结论")
    fact.spot_check = "passed" if passed else "failed"
    if not passed:
        fact.fact_status = "pending"
        for o in db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id,
                                                       SurveyAnswer.qid == fact.qid,
                                                       SurveyAnswer.fact_status == "superseded")):
            o.fact_status = "pending"
        db.flush()
        _flag_conflicts(db, project)
    db.commit()
    audit.record(db, actor=user.username, action="survey.spot_check", result="ok" if passed else "failed",
                 project_code=project.code, answer_id=fact.id, qid=fact.qid)
    return fact


def delete_for_project(db: Session, project_id: int) -> int:
    from . import survey_prep, survey_qedit
    survey_qedit.delete_for_project(db, project_id)                                 # 六期 A241 问卷发放记录
    survey_prep.delete_for_project(db, project_id)                                  # 六期 A105 调研准备工作清单与改动候选
    n = db.execute(delete(SurveyAnswer).where(SurveyAnswer.project_id == project_id)).rowcount or 0
    db.execute(delete(SelfEvalPack).where(SelfEvalPack.project_id == project_id))   # 四期 E3② 客户自评包
    db.execute(delete(SurveyPack).where(SurveyPack.project_id == project_id))
    db.execute(delete(D2Basis).where(D2Basis.project_id == project_id))             # 五期 A58 D2 生成依据（含受访人称呼）
    return n
