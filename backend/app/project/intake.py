"""四期 A32：立项与合同要点卡、授权台账与关口 1 授权条件、先行启动（docs/交付链输入输出方案.md 4.1、4.6、4.7、8.2）。

新建项目三步（网页立项带 intake=true 的项目才走这套规则；命令行与旧项目不受影响）：
1. 上传依据：合同，或先行启动时的中标通知书 / 委托函 / 建议书 / 售前沟通纪要 / 客户确认范围的邮件。
   解析与机密级检测复用 evidence.extract_text（严格保护拒收，严格保护不上传合同、手填要点卡），正文经 storage.py 暂存，
   后台任务 project.contract_card 经 agents/call.py（→ gateway）请交付项目经理 Agent 抽成要点卡（复用 A28② 的做法），
   结果过机密级检测后写进 contract_cards，随后删掉正文。依据不是合同的，整卡 provisional（先行启动 · 待合同确认），
   每个要点的出处标依据名称。
2. 核对要点卡：项目经理逐项标字段状态（已核对 / 合同未写明 / 待与客户澄清 / 合同外新增）后保存为“已核对”；
   要点出现测评、认证、密评结论用语的不可接受，改为差距分析、符合性初判口径才能保存（资质边界）；其余规则检查见 A40。
   已核对的卡不改，补充协议或合同到达时上传出新版本，旧版保留。
3. 授权与成员：授权台账只记签署状态（版本、日期、记录人），追加式留历史；去标识经验积累同意同步 projects.flowback_allowed。

关口 1 进入条件（gate1_missing）：要点卡已核对；先行启动已经部门负责人确认。未满足时阶段不自动推进出“启动”。
六期 A104：授权关口从“开工前”移到“收第一份客户资料之前”，授权书未签回不再卡开工（不再是关口 1 进入条件）。
授权不先行（data_missing）：附件一、附件三（严格保护附件二、附件三）签署前，客户资料导入、自评回收、访谈纪要录入、摘要卡
一律拒收，提示以“授权书未签回”开头——这条与合同是否签订无关（数据保护红线），立项依据本身不受此限；起草启动包、
开启动会、发空白问卷与资料清单不受影响。

六期 A104 签字页核验（verify_signature）：项目经理上传《客户数据授权与告知书》签字页（文字版），机密级检测后正文经
agents/call.py 请咨询协调 Agent 只回答签字、日期、档位、项目四项；程序按回答逐项判定（日期不晚于今天、档位与项目一致），
全过则按本项目档位把必签的授权登记为已签（关口变绿），不过给出原因（原因由程序按项判定生成，不转述模型原文）。
签字页文件与正文都不保存。严格保护签字页不上传（资料不出现场），照旧手工登记授权台账。
承诺签回日期（set_promise）：授权台账追加一行 kind=sign_promise（signed_on 存承诺日期，不算授权种类）；
未签回且承诺日期在一天内或已过的，“我的任务”给项目经理出提醒卡（auth_signback，过期为今天必须），签回即收卡。

先行启动：立项时勾选，部门负责人（业务负责人角色，且不是本项目的项目经理）一键确认；全程提示“先行启动第 N 天 · 合同未签”，
满 EARLY_START_ESCALATE_DAYS 天未签标 overdue（待我处理升级提醒部门负责人）。合同到达：上传合同抽出正式卡后逐字段与临时卡比对，
一致的自动转为已核对；不一致的标“待与客户澄清”，范围、交付件、验收标准有变化的发确认卡，D1 已写的章标“需更新”。
合同未签不能签署 D8、不能登记验收（结项）。

审计只记项目、版本、字数、正文摘要哈希、字段数与状态计数，不记合同原文和要点内容。
"""
from __future__ import annotations

import logging
import uuid
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import allowed, audit
from ..core.config import get_settings
from ..core.db import SessionLocal, utcnow
from ..core.permissions import PROJECT_LEAD, PROJECT_MANAGER, membership, require_manager, roles_of
from ..models import Confirmation, ContractCard, Project, ProjectAuthorization, ProjectMember, User
from ..services import gateway, guard, jobs, storage
from . import bulk, contract_plan, evidence
from ..core.errors import ServiceError, check_rev

logger = logging.getLogger(__name__)

JOB_KIND = "project.contract_card"
AGENT = "consult-coordinator"   # 五期 C6① 收尾：项目经理并入咨询协调（旧代号已停用）
KINDS = ("docx", "pdf", "markdown", "text")
KINDS_MSG = " Word（.docx）、PDF（文字版）、Markdown（.md）和纯文本（.txt）"
MAX_TEXT_CHARS = 60_000
MAX_VALUE = 2000
UPSTREAM = "合同要点卡变更"
CONTRACT_AGENT = "交付项目经理"

# 要点（4.1）：键、名称、驱动什么（界面提示用）
FIELDS: list[tuple[str, str, str]] = [
    ("goal", "目标", "D1 范围确认单"),
    ("scope", "范围", "D1、调研范围、全程范围检查"),
    ("exclusions", "不包含项", "全程范围检查"),
    ("deliverables", "交付件清单", "输出包组件、质量门禁"),
    ("acceptance", "验收标准", "验收阶段逐条对照"),
    ("period", "周期", "关口日期、进度预测"),
    ("milestones", "里程碑", "关口日期"),
    ("payments", "付款节点", "进度预测"),
    ("amount", "合同金额", "报价估算对照"),                      # #1090 C10
    ("consult_tier", "咨询档位", "问卷颗粒度、访谈场次、报价估算"),   # 轻量 / 标准 / 深度，项目经理定
    ("scale", "规模", "报价估算规模系数（机构、系统、受访部门数）"),
    ("tier", "数据处理档位", "立项设置"),
    ("retention", "保留期", "删除计划"),
    ("experience", "是否参与经验积累", "结项复盘入口"),
    ("requirements", "客户书面要求", "项目定制项"),
    ("confidentiality", "保密条款", "项目定制项"),
    ("roles", "双方角色与对接人", "成员、调研受访角色"),
]
FIELD_KEYS = [k for k, _, _ in FIELDS]
FIELD_NAMES = {k: n for k, n, _ in FIELDS}
SCOPE_KEYS = ("goal", "scope", "exclusions", "deliverables", "acceptance")   # 合同到达时有变化发确认卡
# 五期 A77：要点 → D1 启动包表单字段（products/forms/D1.yaml），D1 表单按已核对的卡预填（forms.card_prefill）
D1_KEYS = {"goal": "goal", "scope": "in_scope", "exclusions": "out_of_scope", "period": "period",
           "milestones": "milestones", "deliverables": "deliverables", "acceptance": "acceptance",
           "requirements": "client_requirements", "roles": "roles"}
STATES = {"verified": "已核对", "unstated": "合同未写明", "clarify": "待与客户澄清", "extra": "合同外新增"}
BASIS_KINDS = {"contract": "合同", "award": "中标通知书", "letter": "委托函", "proposal": "建议书",
               "presales": "售前沟通纪要", "email": "客户确认范围的邮件", "supplement": "补充协议", "manual": "手填"}
CONTRACT_BASES = ("contract", "supplement")
# issue 1345（54 v4 f-p-contract）：合同 / 应答书（建议书）/ 售前纪要逐项比对，各取最新一版；不一致的项目经理逐项定
SOURCE_GROUPS = (("contract", CONTRACT_BASES), ("proposal", ("proposal",)), ("presales", ("presales",)))
DECISIONS = {"contract": "以合同为准", "include": "纳入范围", "client": "交客户在启动会上确认"}

AUTH_KINDS = {"annex3": "附件三合同条款", "annex1": "附件一（标准保护）", "annex2": "附件二（严格保护）",
              "deid_consent": "去标识经验积累同意（X.4）", "strict_switch": "中途转严格处理通知",
              "deletion_request": "删除请求"}
AUTH_STATUS = {"signed": "已签", "withdrawn": "已撤回"}
PROMISE_KIND = "sign_promise"           # 六期 A104：承诺签回日期（台账追加行，signed_on 存承诺日期；不在 AUTH_KINDS 里）
PROMISE_STATUS = "promised"
REFUSAL_HEAD = "授权书未签回"            # 六期 A104：资料入口拒收提示统一开头
SIGN_KINDS = ("docx", "pdf", "markdown", "text")
SIGN_KINDS_MSG = " Word（.docx）、PDF（文字版）、Markdown（.md）和纯文本（.txt）"
SIGN_VERSION = "签字页核验"
SIGN_TASK = """

---

## 本次任务：核验《客户数据授权与告知书》签字页

下面给你本项目的项目代号、服务产品、档位，以及客户签回的签字页正文（已经过机密级检测）。只核对，不起草、不改写。
只输出一个 JSON 对象，键固定为：
- signed：页上能看到客户签字或盖章为 true，否则 false；
- signed_on：签署日期，格式 YYYY-MM-DD，看不到填空字符串；
- tier：签字页勾选或写明的档位，只填“标准保护”或“严格保护”，看不出填空字符串；
- project_match：签字页写的项目（代号或名称）与给出的项目一致为 true，否则 false。
不要输出其他键，不要复述签字人姓名和联系方式。
"""

# 五期 A78：是否参与经验积累只读授权台账（去标识经验积累同意，同步 flowback_allowed），卡上不另填
EXPERIENCE_OF = {"signed": "客户已签去标识经验积累同意（X.4）", "withdrawn": "客户已撤回去标识经验积累同意"}
TIER_NAMES = {"standard": "标准保护", "strict": "严格保护"}
LEGACY_TIER_NAMES = {"标准档": "标准保护", "标准数据档": "标准保护", "严格档": "严格保护", "严格数据档": "严格保护"}
CHANGE_KEYS = (*SCOPE_KEYS, "requirements", "confidentiality")   # 新版本与已核对卡不一致发确认卡的要点

TASK = """

---

## 本次任务：从立项依据抽取合同要点卡

下面给你一份立项依据（合同，或合同签订前的中标通知书、委托函、建议书、售前沟通纪要、客户确认范围的邮件）的正文，
已经过机密级检测。只抽取下列要点，不起草任何交付件，不编造依据里没有的内容；依据没写的要点给空字符串。
只输出一个 JSON 对象，键为要点键，值为字符串（多项时每行一项）：
- 不写口令、密钥、IP、个人联系方式；人员只写岗位或角色；
- 不出具或暗示测评、认证、密评结论，合同里有这类字样时照录原意但改写为“差距分析”“符合性初判”；
- deliverables 每行一项合同交付件（照合同名称，如“培训 1 次”也单列）；acceptance 每行一条，写成“交付件名称：验收标准”，
  合同没写验收标准的交付件不编造；
- 正文末尾若有“售前材料”一段，只可用于 goal（背景与目标），其余要点只按合同正文抽取；
- 另加一个键 _low，值为数组，列出你没把握的要点键（依据说法含糊、靠推断、多处说法不一致）；都有把握给空数组。
"""


class IntakeError(ServiceError):
    pass


# ---- 查询 ----

def cards(db: Session, p: Project) -> list[ContractCard]:
    return list(db.scalars(select(ContractCard).where(ContractCard.project_id == p.id)
                           .order_by(ContractCard.version.desc())))


def latest(db: Session, p: Project) -> ContractCard | None:
    return db.scalar(select(ContractCard).where(ContractCard.project_id == p.id)
                     .order_by(ContractCard.version.desc()).limit(1))


def _checked(db: Session, p: Project, provisional: bool | None = None) -> ContractCard | None:
    got = bulk.rows(db, "checked_cards", p.id, lambda ids: bulk.group(db.scalars(select(ContractCard).where(
        ContractCard.project_id.in_(ids), ContractCard.status == "checked").order_by(ContractCard.version.desc())),
        lambda r: r.project_id))
    if got is not None:
        return next((c for c in got if provisional is None or c.provisional is provisional), None)
    stmt = select(ContractCard).where(ContractCard.project_id == p.id, ContractCard.status == "checked")
    if provisional is not None:
        stmt = stmt.where(ContractCard.provisional.is_(provisional))
    return db.scalar(stmt.order_by(ContractCard.version.desc()).limit(1))


def prefill_card(db: Session, p: Project) -> ContractCard | None:
    """五期 A77：驱动 D1 / D2 的要点卡——最新已核对的正式卡，没有再用已核对的先行启动临时卡（来源另标）。"""
    return _checked(db, p, provisional=False) or _checked(db, p, provisional=True)


def d1_card(db: Session, p: Project) -> dict | None:
    """D1 表单预填用：要点按 D1_KEYS 换成表单字段；label 标来源（临时卡写明待合同确认）。"""
    c = prefill_card(db, p)
    if c is None:
        return None
    label = (f"先行启动临时要点卡（第 {c.version} 版，待合同确认）" if c.provisional
             else f"合同要点卡（第 {c.version} 版）")
    return {"version": c.version, "provisional": c.provisional, "label": label,
            "fields": {D1_KEYS[k]: v for k, v in (c.fields or {}).items() if k in D1_KEYS and isinstance(v, dict)}}


def contract_signed(db: Session, p: Project) -> bool:
    """正式合同（非临时卡）的要点卡已核对。"""
    return _checked(db, p, provisional=False) is not None


def auth_state(db: Session, p: Project) -> dict[str, ProjectAuthorization]:
    """每类授权的当前记录（最新一行）。"""
    rows = db.scalars(select(ProjectAuthorization).where(ProjectAuthorization.project_id == p.id,
                                                         ProjectAuthorization.kind != PROMISE_KIND)
                      .order_by(ProjectAuthorization.id))
    return {r.kind: r for r in rows}


def promise(db: Session, p: Project, today: date | None = None) -> dict | None:
    """六期 A104：最新的承诺签回日期；已签回或没登记过返回 None。"""
    got = bulk.rows(db, "auth_promise", p.id, lambda ids: bulk.group(db.scalars(select(ProjectAuthorization).where(
        ProjectAuthorization.project_id.in_(ids), ProjectAuthorization.kind == PROMISE_KIND)
        .order_by(ProjectAuthorization.id.desc())), lambda r: r.project_id))
    r = (got[0] if got else None) if got is not None else db.scalar(select(ProjectAuthorization).where(
        ProjectAuthorization.project_id == p.id, ProjectAuthorization.kind == PROMISE_KIND)
        .order_by(ProjectAuthorization.id.desc()).limit(1))
    if r is None:
        return None
    today = today or date.today()
    return {"due": r.signed_on.isoformat(), "overdue": r.signed_on < today and bool(data_missing(db, p)),
            "recorded_by": r.recorded_by, "recorded_at": r.recorded_at.isoformat() if r.recorded_at else None}


def experience_field(db: Session, p: Project) -> dict:
    r = auth_state(db, p).get("deid_consent")
    value = EXPERIENCE_OF.get(r.status, "") if r is not None else ""
    return {"value": value, "state": "verified" if value else "unstated", "source": "授权台账"}


def card_tier(card: ContractCard | None) -> str | None:
    """要点卡写的档位：只写严格保护 → strict，只写标准保护 → standard，没写或两个都提到 → None（交 A40 K-06 与人判断）。"""
    value = str(((card.fields or {}).get("tier") or {}).get("value", "")) if card is not None else ""
    strict, standard = "严格" in value, "标准" in value
    return "strict" if strict and not standard else "standard" if standard and not strict else None


def tier_conflict(db: Session, p: Project) -> str | None:
    """五期 A78：最新已核对要点卡的档位与项目档位不一致时返回卡上的档位（不自动改档）。"""
    t = card_tier(_checked(db, p))
    return t if p.intake and t is not None and t != p.tier else None


def _signed(state: dict[str, ProjectAuthorization], kind: str) -> bool:
    r = state.get(kind)
    return r is not None and r.status == "signed"


def required_auths(p: Project) -> tuple[str, ...]:
    return ("annex3", "annex2") if p.tier == "strict" else ("annex3", "annex1")


def data_missing(db: Session, p: Project) -> list[str]:
    """导入客户资料前必须已签的授权（未签的名称）；旧流程项目（intake=False）不限。"""
    if not p.intake:
        return []
    state = auth_state(db, p)
    return [AUTH_KINDS[k] for k in required_auths(p) if not _signed(state, k)]


def data_refusal(db: Session, p: Project) -> str:
    """不能导入客户资料时的提示；可以导入返回空串。"""
    if tier_conflict(db, p) == "strict":          # 五期 A78（红线 5）：卡写严格保护、项目按标准保护，确认前不收资料
        return ("合同要点卡写的是严格保护，项目却按标准保护立项；档位确认卡处理并改按严格保护立项、"
                "或补充协议更正要点卡之前，客户资料暂不能导入")
    missing = data_missing(db, p)
    if not missing:
        return ""
    return (f"{REFUSAL_HEAD}：授权台账里{'、'.join(missing)}还没有登记签署，客户资料导入、自评回收、访谈纪要录入暂不能做"
            "（起草、开启动会、发空白问卷与资料清单不受影响；上传签字页核验后放行）")


def gate1_missing(db: Session, p: Project) -> list[str]:
    """关口 1 进入条件里还差的事；旧流程项目返回空。"""
    if not p.intake:
        return []
    out: list[str] = []
    if _checked(db, p) is None:
        out.append("合同要点卡未核对")
    # 六期 A104：授权书未签回不再卡开工，改在客户资料入口拦（data_missing / data_refusal）
    if tier_conflict(db, p):
        out.append("要点卡档位与项目档位不一致待确认")
    if p.early_start_on is not None and not p.early_start_approved_by and not contract_signed(db, p):
        out.append("先行启动待部门负责人确认")
    return out


def early_start(db: Session, p: Project, today: date | None = None) -> dict | None:
    if p.early_start_on is None:
        return None
    signed = contract_signed(db, p)
    days = ((today or date.today()) - p.early_start_on).days + 1
    limit = get_settings().early_start_escalate_days
    return {"on": p.early_start_on.isoformat(), "days": days, "approved": bool(p.early_start_approved_by),
            "approved_by": p.early_start_approved_by, "contract_signed": signed,
            "overdue": not signed and days >= limit, "escalate_days": limit}


def contract_block(db: Session, p: Project) -> str:
    """合同未签时不能出 D8 验收、不能结项；没有限制返回空串。"""
    if p.intake and p.early_start_on is not None and not contract_signed(db, p):
        return "先行启动的项目合同未签（正式合同的要点卡未核对），不能签署 D8 验收、不能结项"
    return ""


def card_out(c: ContractCard) -> dict:
    fields = c.fields or {}
    return {"id": c.id, "version": c.version, "rev": c.rev or 0, "provisional": c.provisional, "basis_kind": c.basis_kind,
            "basis_name": BASIS_KINDS.get(c.basis_kind, c.basis_kind), "status": c.status, "error": c.error,
            "created_by": c.created_by, "created_at": c.created_at.isoformat() if c.created_at else None,
            "checked_by": c.checked_by, "checked_at": c.checked_at.isoformat() if c.checked_at else None,
            "locked_by": c.locked_by or "", "locked_at": c.locked_at.isoformat() if c.locked_at else None,
            "fields": {k: {"value": "", "state": "", "source": "", "confidence": "", **(fields.get(k) or {})}
                       for k in FIELD_KEYS}}


def auth_out(r: ProjectAuthorization) -> dict:
    return {"id": r.id, "kind": r.kind, "name": AUTH_KINDS.get(r.kind, r.kind), "status": r.status,
            "status_name": AUTH_STATUS.get(r.status, r.status), "version": r.version,
            "signed_on": r.signed_on.isoformat(), "recorded_by": r.recorded_by,
            "recorded_at": r.recorded_at.isoformat() if r.recorded_at else None}


def overview(db: Session, p: Project) -> dict:
    from . import cards as card_svc

    history = list(db.scalars(select(ProjectAuthorization).where(ProjectAuthorization.project_id == p.id)
                              .order_by(ProjectAuthorization.id.desc())))
    state = auth_state(db, p)
    consent = card_svc.active_consent(db, p) if p.tier == "strict" else None
    ledger = [{"kind": k, "name": n, "required": k in required_auths(p),
               "current": auth_out(state[k]) if k in state else None}
              for k, n in AUTH_KINDS.items() if not (k == "annex1" and p.tier == "strict")
              and not (k == "annex2" and p.tier != "strict")]
    all_cards = cards(db, p)
    return {
        "intake": p.intake, "tier": p.tier,
        "fields": [{"key": k, "name": n, "drives": d} for k, n, d in FIELDS],
        "states": STATES, "basis_kinds": BASIS_KINDS,
        "card": ({**card_out(all_cards[0]), "fields": {**card_out(all_cards[0])["fields"],
                                                         "experience": experience_field(db, p)}}
                 if all_cards else None),
        "versions": [{"version": c.version, "provisional": c.provisional, "status": c.status,
                      "basis_name": BASIS_KINDS.get(c.basis_kind, c.basis_kind)} for c in all_cards],
        "ledger": ledger, "history": [auth_out(r) for r in history if r.kind != PROMISE_KIND],
        "strict_consent": ({"doc_ref": consent.doc_ref, "signed_on": consent.signed_on.isoformat()}
                           if consent else None),
        "gate1": {"missing": gate1_missing(db, p)}, "data_refusal": data_refusal(db, p),
        "early_start": early_start(db, p), "promise": promise(db, p),
        # 六期 A100：交付件逐条、“请您确认”A 类存疑、初版主计划（按最新草稿或已核对卡现算）
        **contract_plan.outputs(db, p, next((c for c in all_cards if c.status in ("draft", "checked")), None)),
        "quote": _quote(db, p, all_cards[0] if all_cards else None),
        "inconsistencies": inconsistencies(all_cards), "decision_choices": DECISIONS,
    }


def inconsistencies(all_cards: list[ContractCard]) -> list[dict]:
    """issue 1345：合同与应答书、售前纪要逐项比对（各取最新一版抽取完的卡）。别处写了、合同没写或写得不一样的列出；
    合同写了、别处没提的不算。决定存在最新一版卡上（decisions），没有合同卡时不比。"""
    picked = []
    for g, kinds in SOURCE_GROUPS:
        c = next((c for c in all_cards if c.basis_kind in kinds and c.status in ("draft", "checked")), None)
        if c is not None:
            picked.append((g, c))
    if not picked or picked[0][0] != "contract":
        return []
    chosen = (all_cards[0].decisions or {}) if all_cards else {}

    def val(c: ContractCard, k: str) -> str:
        return str(((c.fields or {}).get(k) or {}).get("value", "") or "")

    out = []
    for k in FIELD_KEYS:
        if k == "experience":
            continue
        cv = val(picked[0][1], k)
        if not any(val(c, k) and not _same(val(c, k), cv) for _, c in picked[1:]):
            continue
        out.append({"key": k, "name": FIELD_NAMES[k], "choice": chosen.get(k, ""),
                    "sources": [{"basis_kind": c.basis_kind, "basis_name": BASIS_KINDS.get(c.basis_kind, c.basis_kind),
                                 "version": c.version, "value": val(c, k)} for _, c in picked]})
    return out


def _baseline_card(db: Session, user: User, p: Project, action: str) -> ContractCard:
    _require_manager(db, user, p, action)
    if not p.intake:
        raise IntakeError(409, "本项目不是按新立项流程建的")
    _lock(db, p)
    card = latest(db, p)
    if card is None or card.status in ("extracting", "failed"):
        raise IntakeError(409, "还没有抽取完成的合同要点卡")
    if card.locked_at is not None:
        raise IntakeError(409, "范围基线已锁定；之后的改动请在变更登记册登记")
    return card


def decide(db: Session, user: User, p: Project, key: str, choice: str) -> None:
    """不一致项逐项定：以合同为准 / 纳入范围 / 交客户在启动会上确认（后者进启动会“请您确认”A 类）。"""
    action = "project.contract_card.decide"
    card = _baseline_card(db, user, p, action)
    if choice not in DECISIONS:
        raise IntakeError(422, "只能选：" + "、".join(DECISIONS.values()))
    if key not in {x["key"] for x in inconsistencies(cards(db, p))}:
        raise IntakeError(422, "这一要点合同与应答书、售前纪要一致，不用定")
    card.decisions = {**(card.decisions or {}), key: choice}
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 version=card.version, key=key, choice=choice)


def lock_baseline(db: Session, user: User, p: Project) -> None:
    """项目经理核对完成并锁定：要点卡已核对、不一致项都定了才能锁。锁的是范围基线（变更登记、验收对照它）；
    启动会确认单签回仍是关口 1（客户确认），二者分开。"""
    action = "project.contract_card.lock"
    card = _baseline_card(db, user, p, action)
    if card.status != "checked":
        raise IntakeError(409, "要点卡还没核对完成，先在“要点卡”核对")
    rows = inconsistencies(cards(db, p))
    open_ = [x["name"] for x in rows if not x["choice"]]
    if open_:
        raise IntakeError(409, "还有不一致项没定：" + "、".join(open_))
    card.locked_by, card.locked_at = user.username, utcnow()
    db.commit()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, version=card.version,
                 diff=len(rows), client=sum(1 for x in rows if x["choice"] == "client"))


def _quote(db: Session, p: Project, card: ContractCard | None) -> dict | None:
    """#1090 C10：报价估算（只作对照）；产品配置 quote: 覆盖试行数值。"""
    from ..products import config
    from . import configs, quote

    if card is None:
        return None
    try:
        override = config.product(configs.product(db, p)).raw.get("quote")
    except config.CatalogError:
        override = None
    fields = dict(card.fields or {})
    if not quote.parse_tier(quote._value(fields, "consult_tier")):     # #1128 要点卡没写档位时按立项选的档位估算
        from . import depth
        fields["consult_tier"] = depth.get(db, p)
    return quote.estimate(fields, override if isinstance(override, dict) else None)


def ledger_view(db: Session, p: Project) -> dict:
    """六期 A104：授权台账只读（成员可看；A120 数据处置消费）。只有签署状态与日期，不含附件正文。"""
    o = overview(db, p)
    return {"intake": p.intake, "tier": p.tier, "required": [AUTH_KINDS[k] for k in required_auths(p)],
            "signed": not data_missing(db, p), "ledger": o["ledger"], "history": o["history"],
            "data_refusal": o["data_refusal"], "promise": o["promise"], "strict_consent": o["strict_consent"],
            "meeting_updates": meeting_updates(db, p)}


def meeting_updates(db: Session, p: Project) -> list[dict]:
    """六期 A103 对接：会议回流 E 类（档位、签署人、传递方式等）确认后的刷新事件，台账页提示项目经理核对。
    只提示不自动改档、不代登记签署（档位变化仍走档位确认卡，签署仍凭签字页或手工登记）。"""
    from . import meetings

    return meetings.events(db, p, "auth_ledger")


# ---- 权限 ----

def _require_manager(db: Session, user: User, p: Project, action: str) -> None:
    require_manager(db, user, p, "只有本项目的项目经理能维护合同要点卡和授权台账", err=IntakeError, action=action, commit=True)


def _lock(db: Session, p: Project) -> None:
    db.refresh(p, with_for_update=True)


def _next_version(db: Session, p: Project) -> int:
    return (db.scalar(select(func.max(ContractCard.version)).where(ContractCard.project_id == p.id)) or 0) + 1


# ---- 第一步：上传依据 ----

def upload_basis(db: Session, user: User, p: Project, basis_kind: str, filename: str, data: bytes,
                 presales: tuple[str, bytes] | None = None) -> ContractCard:
    """presales：选填的售前材料（六期 A100），同样过格式与机密级检测，只用于背景与目标，随依据正文一并删除。"""
    action = "project.contract_card.upload"
    _require_manager(db, user, p, action)
    if not p.intake:
        raise IntakeError(409, "本项目不是按新立项流程建的，合同要点请在 D1 表单里导入")
    if basis_kind not in BASIS_KINDS or basis_kind == "manual":
        raise IntakeError(422, "依据类型只能是：" + "、".join(v for k, v in BASIS_KINDS.items() if k != "manual"))
    if basis_kind not in CONTRACT_BASES and p.early_start_on is None:
        raise IntakeError(422, "合同未签请在立项时选“合同未签，先行启动”；已签合同请上传合同")
    cur = latest(db, p)
    if cur is not None and cur.status == "extracting":
        raise IntakeError(409, "上一份依据还在抽取，请稍候")
    try:
        text = evidence.extract_text(db, user, p, filename, data, action=action, label="立项依据",
                                     kinds=KINDS, kinds_msg=KINDS_MSG, basis=basis_kind)
        if presales is not None:
            extra = evidence.extract_text(db, user, p, presales[0], presales[1], action=action, label="售前材料",
                                          kinds=KINDS, kinds_msg=KINDS_MSG, basis="presales")
            text = "\n\n".join((text, contract_plan.PRESALES_MARK + "\n" + extra))
    except evidence.EvidenceError as e:
        raise IntakeError(e.status, e.detail) from None
    if not storage.enabled():
        raise IntakeError(503, "对象存储未启用，暂时不能导入依据；可以先手填要点卡")
    _lock(db, p)
    prefix = f"{p.code}/contract_card/{uuid.uuid4().hex}/"
    storage.put(evidence.AREA, prefix + "basis.txt", text.encode("utf-8"), "text/plain; charset=utf-8")
    card = ContractCard(project_id=p.id, version=_next_version(db, p), provisional=basis_kind not in CONTRACT_BASES,
                        basis_kind=basis_kind, status="extracting", fields={}, created_by=user.username)
    db.add(card)
    db.flush()
    job_id = jobs.enqueue(db, JOB_KIND, {"project": p.code, "card": card.id, "user": user.username, "prefix": prefix},
                          created_by=user.username, project_code=p.code, max_attempts=2)
    audit.record(db, actor=user.username, action=action, result="queued", project_code=p.code, version=card.version,
                 basis=basis_kind, chars=len(text), digest=evidence.text_digest(text), job=job_id)
    db.commit()
    return card


def _message(text: str) -> str:
    keys = "\n".join(f"- {k}（{n}）" for k, n, _ in FIELDS)
    return "要点：\n" + keys + "\n\n依据正文：\n" + text[:MAX_TEXT_CHARS]


def normalize(data: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    for k in FIELD_KEYS:
        v = data.get(k)
        if isinstance(v, dict):
            v = v.get("value")
        if isinstance(v, list):
            v = "\n".join(" ".join(str(x).split()) for x in v if x not in (None, ""))
        if v is None:
            continue
        v = str(v).strip()
        if v:
            out[k] = v[:MAX_VALUE]
    return out


def low_keys(data: dict) -> set[str]:
    """六期 #1296：模型自报没把握的要点键（_low），只认要点键。"""
    low = data.get("_low")
    return {str(k) for k in low if str(k) in FIELD_KEYS} if isinstance(low, list) else set()


def _extracted(value: str, low: bool, base: str, cl: list[tuple[int, str]]) -> dict:
    """抽出的一个要点：模型自报没把握、或合同有条号却找不到出处的为低置信，留给项目经理标状态；其余自动已核对。"""
    if not value:
        return {"value": "", "state": "unstated", "source": "", "confidence": ""}
    source = contract_plan.clause_source(base, value, cl)
    conf = "low" if low or (cl and source == base) else "high"
    return {"value": value, "state": "verified" if conf == "high" else "", "source": source, "confidence": conf}


def _same(a: str, b: str) -> bool:
    return "".join(a.split()) == "".join(b.split())


def _compare(db: Session, p: Project, card: ContractCard, prev: ContractCard) -> list[str]:
    """新版本与最新已核对卡逐字段比对（五期 A78：合同到达比先行启动临时卡，补充协议比上一核对版）。
    一致的转为已核对；不一致的标待澄清，范围类与客户书面要求、保密条款发确认卡。返回不一致的键。"""
    basis = BASIS_KINDS.get(card.basis_kind, card.basis_kind)
    other = "先行启动卡" if prev.provisional else f"第 {prev.version} 版要点卡"
    fields, diff = dict(card.fields), []
    for k in FIELD_KEYS:
        if k == "experience":                      # 只读授权台账，不比对
            continue
        new, old = fields.get(k, {}).get("value", ""), (prev.fields or {}).get(k, {}).get("value", "")
        if _same(new, old):
            fields[k] = {**fields.get(k, {"value": new}), "state": "verified" if new else "unstated",
                         "source": f"{basis}（与{other}一致）" if new else basis}
            continue
        diff.append(k)
        fields[k] = {**fields.get(k, {"value": new}), "state": "clarify", "source": f"{basis}（与{other}不一致）"}
    card.fields = fields
    for k in (k for k in diff if k in CHANGE_KEYS):
        title = (f"合同与先行启动要点卡不一致：{FIELD_NAMES[k]}" if prev.provisional and not card.provisional
                 else f"{basis}与第 {prev.version} 版要点卡不一致：{FIELD_NAMES[k]}")
        impact = ("影响项目定制项（客户书面要求层），核对完成后按新约定转定制项" if k in ("requirements", "confidentiality")
                  else "影响 D1 范围确认单及下游交付件")
        exists = db.scalar(select(Confirmation.id).where(Confirmation.project_id == p.id, Confirmation.status == "open",
                                                         Confirmation.title == title))
        if exists is None:
            db.add(Confirmation(
                project_id=p.id, kind="范围确认", title=title, agent=f"{CONTRACT_AGENT} Agent", agent_code=AGENT,
                options=[{"key": "A", "text": f"按{basis}，已做的工作按新约定调整"},
                         {"key": "B", "text": f"保留{other}的约定，与客户再确认"}],
                recommendation="A", reason=f"{basis}与{other}在这一要点上不一致",
                impact=impact, deliverable_code="D1" if p.deliverables else "",
                created_by="platform", subject=f"contract_card:{card.version}:{k}"))
    if diff:
        from . import loops
        loops.on_upstream_change(db, p, UPSTREAM, [("D1", None)])
    if not diff:
        card.status, card.checked_by, card.checked_at = "checked", "platform", utcnow()
    return diff


def run(db: Session, user: User, p: Project, card: ContractCard, prefix: str) -> dict:
    text = storage.get(evidence.AREA, prefix + "basis.txt").decode("utf-8")
    res = call.call(db, AGENT, _message(text), actor=user.username, extra=TASK, project=p, parse=call.json_object)
    values = normalize(res.data or {})            # 演示模式没有结构化输出，留空由项目经理手填
    low = low_keys(res.data or {})
    if values and guard.check("\n".join(values.values())).blocked:
        raise jobs.JobError("抽取结果命中机密级检测，未保存", retry=False)
    source = BASIS_KINDS[card.basis_kind]
    cl = contract_plan.clauses(text)           # 六期 A100：出处标到“合同第 n 条”，原文随后删除
    card.fields = {k: _extracted(values.get(k, ""), k in low, source, cl) for k in FIELD_KEYS}
    card.fields["experience"] = experience_field(db, p)
    card.status = "draft"
    diff: list[str] = []
    # 五期 A78：比对对象是最新已核对卡（临时或正式）；补充协议只写改动，没写的要点沿用上一核对版
    prev = db.scalar(select(ContractCard).where(ContractCard.project_id == p.id, ContractCard.id != card.id,
                                                ContractCard.status == "checked")
                     .order_by(ContractCard.version.desc()).limit(1))
    if prev is not None:
        if card.basis_kind == "supplement":
            card.fields = {k: (v if v.get("value") or not (prev.fields or {}).get(k, {}).get("value")
                               else {**prev.fields[k], "source": f"沿用第 {prev.version} 版"})
                           for k, v in card.fields.items()}
        diff = _compare(db, p, card, prev)
    storage.delete(evidence.AREA, prefix + "basis.txt")          # 依据正文不留存
    if card.status == "checked":
        after_checked(db, user, p, card)
    return {"fields": len(values), "demo": bool(res.completion.demo), "compared": prev is not None,
            "diff": len(diff), "auto_checked": card.status == "checked"}


@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == payload.get("project", "")))
        card = db.get(ContractCard, int(payload.get("card", 0) or 0))
        user = db.scalar(select(User).where(User.username == payload.get("user", "")))
        if p is None or card is None or card.project_id != p.id:
            raise jobs.JobError("项目或要点卡不存在", retry=False)
        if user is None or not user.is_active or membership(db, p.id, user.id) is None:
            card.status, card.error = "failed", "发起人已不是项目成员"
            db.commit()
            raise jobs.JobError("发起人已不是项目成员", retry=False)
        action = "project.contract_card.extract"
        try:
            out = run(db, user, p, card, str(payload.get("prefix", "")))
        except (gateway.GatewayError, call.OutputInvalid, call.AgentUnavailable, call.QualificationBlocked,
                jobs.JobError, storage.StorageError) as e:
            db.rollback()
            card = db.get(ContractCard, card.id)
            card.status, card.error = "failed", "抽取失败，可重新上传依据或直接手填"
            try:
                storage.delete(evidence.AREA, str(payload.get("prefix", "")) + "basis.txt")
            except storage.StorageError as e:  # 依据临时件删不掉不影响失败收尾，记一笔留给存储巡检（A196 CQ-19）
                logger.warning("抽取失败后删除依据临时件失败：%s", type(e).__name__)
            audit.record(db, actor=user.username, action=action, result="error", project_code=p.code,
                         version=card.version, reason=type(e).__name__)
            db.commit()
            raise jobs.JobError(f"抽取失败（{type(e).__name__}），可重新上传或直接手填", retry=False) from e
        audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                     version=card.version, **out)
        db.commit()


# ---- 第二步：核对要点卡 ----

def save_card(db: Session, user: User, p: Project, fields: dict, checked: bool,
              base_rev: int | None = None) -> ContractCard:
    """保存要点卡。没有卡时新建手填卡（严格保护、或没有依据文件）；已核对的卡不改。
    六期 #1296：checked=True 时只有内容没改过的低置信要点必须标状态，其余没标的按有内容“已核对”、没内容“合同未写明”补齐。"""
    from .quality import qualification_matches

    action = "project.contract_card.save"
    _require_manager(db, user, p, action)
    if not p.intake:
        raise IntakeError(409, "本项目不是按新立项流程建的")
    _lock(db, p)
    card = latest(db, p)
    if card is not None and card.status == "extracting":
        raise IntakeError(409, "依据还在抽取，请稍候")
    if card is not None and card.status == "checked":
        raise IntakeError(409, "已核对的要点卡不改；补充协议或合同到达请上传，出新版本")
    check_rev("要点卡", card.rev if card is not None else 0, base_rev)   # A199：并发保存不静默覆盖
    clean: dict[str, dict] = {}
    for k in FIELD_KEYS:
        raw = fields.get(k) or {}
        if not isinstance(raw, dict):
            raise IntakeError(422, f"{FIELD_NAMES[k]}格式不对")
        value = str(raw.get("value", "")).strip()
        state = str(raw.get("state", "")).strip()
        if len(value) > MAX_VALUE:
            raise IntakeError(422, f"{FIELD_NAMES[k]}不超过 {MAX_VALUE} 字")
        if state and state not in STATES:
            raise IntakeError(422, "字段状态只能是：" + "、".join(STATES.values()))
        old = ((card.fields if card else {}) or {}).get(k) or {}
        kept = old.get("value", "") == value
        source = old.get("source", "") if kept else ("项目经理填写" if value else "")
        clean[k] = {"value": value, "state": state, "source": source,
                    "confidence": old.get("confidence", "") if kept else ""}
    clean["experience"] = experience_field(db, p)          # 五期 A78：只读授权台账
    text = "\n".join(v["value"] for v in clean.values() if v["value"])
    if text and qualification_matches(text):
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code,
                     reason="qualification")
        db.commit()
        raise IntakeError(422, "不可接受：要点里出现测评、认证或密评结论用语，请改为“差距分析”“符合性初判”“整改建议”的口径后再保存")
    r = guard.check(text) if text else None
    if r is not None and r.blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=p.code, reason="guard",
                     categories=sorted({f.kind for f in r.findings}))
        db.commit()
        raise IntakeError(422, {"blocked": True, "summary": f"{r.summary()}，要点卡没有保存",
                                "findings": [{"kind": f.kind, "label": f.label} for f in r.findings[:10]]})
    if checked:
        lacking = [FIELD_NAMES[k] for k, v in clean.items() if not v["state"] and v.get("confidence") == "low"]
        if lacking:
            raise IntakeError(422, "以下低置信要点还没标状态：" + "、".join(lacking))
        for v in clean.values():
            v["state"] = v["state"] or ("verified" if v["value"] else "unstated")
        empty = [FIELD_NAMES[k] for k, v in clean.items() if v["state"] == "verified" and not v["value"]]
        if empty:
            raise IntakeError(422, "以下要点标了已核对但没有内容，请填写或改标“合同未写明”：" + "、".join(empty))
    if card is None or card.status == "failed":
        provisional = p.early_start_on is not None and not contract_signed(db, p)
        card = ContractCard(project_id=p.id, version=_next_version(db, p), provisional=provisional,
                            basis_kind="manual", status="draft", fields={}, created_by=user.username)
        db.add(card)
    card.fields = clean
    card.rev = (card.rev or 0) + 1
    if checked:
        earlier = _checked(db, p)                  # 核对前已有核对过的旧版：本版是新版本
        card.status, card.checked_by, card.checked_at = "checked", user.username, utcnow()
        if earlier is not None and earlier.version < card.version:
            from . import loops
            loops.on_upstream_change(db, p, UPSTREAM, [("D1", None), ("D2", None)])   # A77：D1、D2 按新卡标“需更新”
    db.flush()
    counts = {s: sum(1 for v in clean.values() if v["state"] == s) for s in STATES}
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, version=card.version,
                 checked=checked, provisional=card.provisional, chars=len(text), **counts)
    if checked:
        after_checked(db, user, p, card)
    db.commit()
    db.refresh(card)
    return card


def after_checked(db: Session, user: User, p: Project, card: ContractCard) -> None:
    """五期 A78：要点卡核对完成后——档位与项目不一致发范围确认卡（不自动改档，推荐保住严格保护）；
    保密条款按行转定制项（客户书面要求层，同 D1 客户要求栏）。会提交。"""
    from . import customizations, loops

    t = card_tier(card)
    if t is not None and t != p.tier:
        card_name, proj_name = TIER_NAMES[t], TIER_NAMES.get(p.tier, p.tier)
        if t == "strict":
            options = ["项目改按严格保护（立项设置改档位、签附件二，资料不出客户现场）", "维持标准保护，补充协议更正要点卡档位"]
        else:
            options = ["维持严格保护，补充协议更正要点卡档位", "项目改按标准保护（放宽档位，须客户书面确认并经负责人同意）"]
        loops.platform_card(db, p, "范围确认", f"tier:{card.version}",
                            f"合同要点卡档位（{card_name}）与项目档位（{proj_name}）不一致", options,
                            recommendation="A", reason="档位决定资料能否离开客户现场（数据保护红线），平台不自动改档",
                            impact="影响授权台账（附件一或附件二）、资料导入和全部交付件的写法", created_by=user.username)
    db.commit()
    conf = str(((card.fields or {}).get("confidentiality") or {}).get("value", ""))
    if conf:
        customizations.from_d1(db, user, p, conf, source="card")


# ---- 第三步：授权台账 ----

def record_auth(db: Session, user: User, p: Project, kind: str, status: str, version: str,
                signed_on: date) -> ProjectAuthorization:
    action = "project.authorization.record"
    _require_manager(db, user, p, action)
    if kind not in AUTH_KINDS:
        raise IntakeError(422, "授权类型只能是：" + "、".join(AUTH_KINDS.values()))
    if (kind == "annex1" and p.tier == "strict") or (kind == "annex2" and p.tier != "strict"):
        raise IntakeError(422, "附件一用于标准保护，附件二用于严格保护")
    if status not in AUTH_STATUS:
        raise IntakeError(422, "状态只能是已签或已撤回")
    version = " ".join(version.split())[:32]
    if version and guard.check(version).blocked:
        raise IntakeError(422, "版本号命中机密级检测，请只写版本编号")
    if signed_on > date.today():
        raise IntakeError(422, "签署日期不能晚于今天")
    _lock(db, p)
    r = ProjectAuthorization(project_id=p.id, kind=kind, status=status, version=version, signed_on=signed_on,
                             recorded_by=user.username)
    db.add(r)
    if kind == "deid_consent":
        p.flowback_allowed = status == "signed"           # 未同意或已撤回：结项复盘不能提交沉淀候选
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code, kind=kind,
                 status=status, signed_on=signed_on.isoformat())
    db.commit()
    db.refresh(r)
    return r


# ---- 六期 A104：签字页核验、承诺签回日期 ----

def _sign_message(p: Project, text: str) -> str:
    return (f"项目代号：{p.code}\n服务产品：{p.service}\n档位：{TIER_NAMES.get(p.tier, p.tier)}\n\n"
            f"签字页正文：\n{text[:MAX_TEXT_CHARS]}")


def _sign_reasons(p: Project, data: dict | None, today: date) -> tuple[list[str], date | None]:
    """按 Agent 的四项回答逐项判定；原因由程序生成，不转述模型原文。"""
    if not isinstance(data, dict):
        return ["没有拿到核验结果（模型演示模式或输出无法解析），请重新上传或手工登记授权台账"], None
    reasons: list[str] = []
    if data.get("signed") is not True:
        reasons.append("未见客户签字或盖章")
    signed_on: date | None = None
    try:
        signed_on = date.fromisoformat(str(data.get("signed_on") or "").strip())
    except ValueError:
        reasons.append("签署日期缺失或无法识别")
    else:
        if signed_on > today:
            reasons.append("签署日期晚于今天")
            signed_on = None
    tier = str(data.get("tier") or "")
    tier = LEGACY_TIER_NAMES.get(tier, tier)      # A194：已签回的旧版签字页印的是“标准档/严格档”，照认
    expect = TIER_NAMES.get(p.tier, p.tier)
    if tier != expect:
        reasons.append(f"签字页档位（{tier if tier in TIER_NAMES.values() else '未写明'}）与项目档位（{expect}）不一致")
    if data.get("project_match") is not True:
        reasons.append("签字页上的项目与本项目不一致")
    return reasons, signed_on


def verify_signature(db: Session, user: User, p: Project, filename: str, data: bytes) -> dict:
    """上传签字页 → 机密级检测 → Agent 核验 → 全过则登记必签授权（关口变绿）；不过返回原因。文件与正文不保存。"""
    action = "project.authorization.verify"
    _require_manager(db, user, p, action)
    if not p.intake:
        raise IntakeError(409, "本项目不是按新立项流程建的，没有授权台账")
    if p.tier == "strict":
        raise IntakeError(422, "严格保护签字页留在客户现场，不上传；请在授权台账手工登记附件二、附件三的签署")
    try:
        text = evidence.extract_text(db, user, p, filename, data, action=action, label="签字页",
                                     kinds=SIGN_KINDS, kinds_msg=SIGN_KINDS_MSG)
    except evidence.EvidenceError as e:
        raise IntakeError(e.status, e.detail) from None
    try:
        res = call.call(db, AGENT, _sign_message(p, text), actor=user.username, extra=SIGN_TASK, project=p,
                        parse=call.json_object)
        out = res.data
    except (gateway.GatewayError, call.OutputInvalid, call.AgentUnavailable, call.QualificationBlocked) as e:
        audit.record(db, actor=user.username, action=action, result="error", project_code=p.code,
                     reason=type(e).__name__, chars=len(text), digest=evidence.text_digest(text))
        db.commit()
        raise IntakeError(503, "签字页核验暂时不可用，请稍后重试或手工登记授权台账") from None
    reasons, signed_on = _sign_reasons(p, out, date.today())
    if reasons:
        audit.record(db, actor=user.username, action=action, result="rejected", project_code=p.code,
                     reasons=len(reasons), chars=len(text), digest=evidence.text_digest(text))
        db.commit()
        return {"passed": False, "reasons": reasons, "signed_on": None, "ledger": ledger_view(db, p)}
    assert signed_on is not None
    _lock(db, p)
    for kind in required_auths(p):
        db.add(ProjectAuthorization(project_id=p.id, kind=kind, status="signed", version=SIGN_VERSION,
                                    signed_on=signed_on, recorded_by=user.username))
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 kinds=list(required_auths(p)), signed_on=signed_on.isoformat(), chars=len(text),
                 digest=evidence.text_digest(text))
    db.commit()
    return {"passed": True, "reasons": [], "signed_on": signed_on.isoformat(), "ledger": ledger_view(db, p)}


def set_promise(db: Session, user: User, p: Project, due: date) -> ProjectAuthorization:
    """登记客户承诺签回授权书的日期（追加式）；到期前一天起“我的任务”出提醒卡。"""
    action = "project.authorization.promise"
    _require_manager(db, user, p, action)
    if not p.intake:
        raise IntakeError(409, "本项目不是按新立项流程建的，没有授权台账")
    if not data_missing(db, p):
        raise IntakeError(409, "授权书已签回，不需要登记承诺签回日期")
    _lock(db, p)
    r = ProjectAuthorization(project_id=p.id, kind=PROMISE_KIND, status=PROMISE_STATUS, version="", signed_on=due,
                             recorded_by=user.username)
    db.add(r)
    db.flush()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code,
                 due=due.isoformat())
    db.commit()
    db.refresh(r)
    return r


def signback_reminders(db: Session, project_ids: set[int], today: date | None = None) -> list[tuple[Project, date]]:
    """未签回且承诺日期在一天内或已过的项目（我的任务提醒卡用）。"""
    today = today or date.today()
    out: list[tuple[Project, date]] = []
    projects = {p.id: p for p in db.scalars(select(Project).where(Project.id.in_(project_ids)))}   # #1115：一次取齐
    for pid in project_ids:
        p = projects.get(pid)
        if p is None or not p.intake or p.deleted_at is not None:
            continue
        pr = promise(db, p, today)
        if pr is None or not data_missing(db, p):
            continue
        due = date.fromisoformat(pr["due"])
        if due <= today + timedelta(days=1):
            out.append((p, due))
    return out


# ---- 先行启动 ----

NOT_LEAD = "先行启动须由部门负责人（业务负责人角色）确认"
SELF_APPROVE = "你是本项目项目经理，需另一位负责人确认"


def early_start_blocked(db: Session, user: User, p: Project) -> str | None:
    """六期 F1：先行启动确认的角色校验（写签分离），approve 与 allowed_actions 共用。"""
    if PROJECT_LEAD not in roles_of(db, user.id):
        return NOT_LEAD
    m = membership(db, p.id, user.id)
    if m is not None and m.project_role == PROJECT_MANAGER:
        return SELF_APPROVE
    return None


def approve_early_start(db: Session, user: User, p: Project) -> Project:
    """部门负责人一键确认先行启动：须持业务负责人角色，且不是本项目的项目经理（不签合同就投入人力，须由人担责）。"""
    action = "project.early_start.approve"
    if why := early_start_blocked(db, user, p):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=p.code,
                     reason="not_lead" if why == NOT_LEAD else "self_approve")
        db.commit()
        raise IntakeError(403, why)
    if p.early_start_on is None:
        raise IntakeError(409, "本项目没有申请先行启动")
    if p.early_start_approved_by:
        raise IntakeError(409, "先行启动已确认")
    p.early_start_approved_by, p.early_start_approved_at = user.username, utcnow()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=p.code)
    db.commit()
    return p


def pending_early_starts(db: Session, user: User) -> list[dict]:
    """待部门负责人确认或合同超期未签的先行启动项目（只给业务负责人看，只含元数据）。"""
    rows = db.scalars(select(Project).where(Project.early_start_on.is_not(None), Project.deleted_at.is_(None))
                      .order_by(Project.early_start_on))
    out = []
    for p in rows:
        st = early_start(db, p)
        if st is None or (st["approved"] and not st["overdue"]) or st["contract_signed"]:
            continue
        mgr = db.scalar(select(User.username).join(ProjectMember, ProjectMember.user_id == User.id)
                        .where(ProjectMember.project_id == p.id, ProjectMember.project_role == PROJECT_MANAGER)
                        .limit(1))
        acts = allowed.pack({} if st["approved"] else {"approve": early_start_blocked(db, user, p)})
        out.append({"id": p.id, "code": p.code, "service": p.service, "manager": mgr or "", **st, **acts})
    return out


def delete_for_project(db: Session, pid: int) -> int:
    """删除项目时清掉要点卡（含合同要点）；授权台账只有签署状态，留作删除证明的依据。"""
    from sqlalchemy import delete

    return db.execute(delete(ContractCard).where(ContractCard.project_id == pid)).rowcount or 0

