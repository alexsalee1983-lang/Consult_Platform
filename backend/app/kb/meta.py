"""知识库元数据：取值表与校验规则，依据 agents/01_公共规范.md 第 7 节（第一期标准）。

改这里的取值必须同步公共规范第 7 节（公共规范的修改要负责人同意），并更新 tests/test_kb_schema.py。

公共规范字段 → 代码字段（条目 KbItem / 版本 KbVersion，见 app/models/kb.py；建条目用 app/kb/items.py 的
ItemMeta / VersionContent）：

| 公共规范 | 代码 | 取值 |
|---|---|---|
| doc_id | KbItem.doc_id | 自动分配，KB-000123（B15 起，格式见 DOC_ID_RE；旧格式见 LEGACY_DOC_ID_RE，只做别名） |
| 标题 | KbVersion.title / VersionContent.title | |
| 层级 | KbItem.layer / ItemMeta.layer | LAYERS 的键：L1～L5 |
| 一级目录 | domain | DOMAINS 的键：GOV / CMP / DAT / OPS / RES / ARC |
| 服务产品 | product | PRODUCTS 的键：SOC / GEN |
| 交付阶段 | stage | STAGES：启动……通用（中文） |
| 交付物类型 | doc_type | DOC_TYPES 的键：TPL / GLD / POL / MTD / REF / MAP / CAS / OBJ / PIT / SRC（依据原文，二期 B7）/ ENF / RAR / BMK / GLS（扩展分类，决策记录 2026-11-16） |
| 能力域标签 | capabilities | CAPABILITIES：管理 / 运营 / 技术支撑（列表） |
| 适用行业 | industries | 中文列表，取值见 INDUSTRIES，通用的填 ["通用"] |
| 密级 | classification | internal 内部 / restricted 受限 |
| 脱敏状态 | KbVersion.deid_status | pending 未脱敏 / passed 已脱敏 / not_needed 无需脱敏 / virtual 虚拟基线免脱敏（非生产） |
| 来源 | source_type | expert 专家萃取 / project 项目沉淀 / public 公开资料 / internal 公司内部制度改造 |
| 授权编号、标准编号 | source_detail | 选填（A96 起内部资料不逐份填授权编号） |
| 负责人 | KbItem.owner | 用户名 |
| 版本 | KbVersion.version | 1, 2, 3……自动递增 |
| 生效日期 / 复审日期 | effective_date / review_date | 复审日期不填时按层级和交付物类型自动算 |
| 可见角色 | visible_roles | consultant / presales / admin（列表） |
| 依据：文件名 / 版本号 / 生效状态 | ref_document / ref_version / ref_status | L4 必填；ref_status 为 current / upcoming / repealed / superseded（已被替代，二期 B7） |
| 依据：文号或标准号 / 替代文件 | ref_code / ref_replaced_by | L4 可选（二期 B7）；已被替代的写替代文件名和版本 |
"""
from __future__ import annotations

import calendar
import re
from datetime import date

# 层级
LAYERS = {
    "L1": "方法论", "L2": "交付包", "L3": "领域知识", "L4": "依据", "L5": "经验",
}
# 一级目录（缩写 → 名称）
DOMAINS = {
    "GOV": "安全战略与治理", "CMP": "合规与认证", "DAT": "数据安全与隐私",
    "OPS": "安全运营", "RES": "应急与韧性", "ARC": "安全架构与新兴技术",
}
# 服务产品（缩写 → 名称）。第一期只有 SOC 运营体系设计（决策记录 2026-11-07）；
# GEN 用于不限服务产品的通用知识（L1 方法论、L3 领域知识、L4 依据等）。新增产品时在这里登记缩写。
PRODUCTS = {
    "SOC": "SOC 运营体系设计",
    "ISO": "ISO 27001 认证咨询",
    "DSM": "数据安全管理体系",
    "IRE": "事件后 E2E 评估与整改",
    "NSG": "网络安全治理规划",
    "GEN": "通用（不限服务产品）",
}
SOURCE_PENDING = "待补字段："            # #746：投料自动起草推不出来源信息时，来源说明末尾的标记（提交前须补齐）
# 适用行业（三期 B15 取值表，负责人 11-21 定）：多选；“通用”不和具体行业同时出现
INDUSTRIES = ("通用", "银行", "证券", "保险", "电力", "制造", "政务", "医疗", "运营商")
# 交付阶段
STAGES = ("启动", "调研", "分析", "设计", "落地辅导", "验收", "通用")
# 交付物类型（缩写 → 名称）
DOC_TYPES = {
    "TPL": "模板", "GLD": "黄金样例", "POL": "制度母版", "MTD": "方法说明", "REF": "依据解读",
    "MAP": "映射矩阵", "CAS": "案例", "OBJ": "异议应答", "PIT": "踩坑记录", "SRC": "依据原文",
    "ENF": "执法案例", "RAR": "参考架构", "BMK": "基准数据", "GLS": "术语对照",
}
# 知识类型（三期 B35 最小版，知识区迁移 k0017）：公司做法、黄金样例只能靠人——Agent 或规划会话起草、专家确认；
# 必须有作者以外的知识专家人工内容审核通过才能发布进检索（review.publish 守卫），不收公开资料。评分锚定与四格内容留四期 B35。
KNOWLEDGE_KINDS = {"": "通用", "practice": "公司做法", "golden": "黄金样例", "industry": "行业参考"}   # industry：六期 B68，k0029
PRACTICE_TYPES = ("TPL", "MTD", "CAS", "PIT", "POL", "OBJ", "BMK")   # 模板、方法、案例、常见坑、制度母版、异议应答、经验数值
EXPERT_ONLY_KINDS = ("practice", "golden")
# 知识层（唯一常量，六期 O7；总成 v3.5 6.0 第 2 条 D4）：依据、方法、实践、样例四层 + 行业参考。
# 槽位新格式“检查点 × 层 × 适用范围”的 layer、知识全景的列、试写校准的层都从这里取；依据按条款清单逐条核对，其余按条数。
# 条目层先看知识类型（行业参考 industry、黄金样例 golden、公司做法 practice），再按类型推出。
INDUSTRY_LAYER = "行业参考"
KNOWLEDGE_LAYERS = {"依据": ("SRC", "REF", "ENF"), "方法": ("MTD", "TPL", "MAP", "POL", "GLS"),
                    "实践": ("PIT", "CAS", "OBJ"), "样例": ("GLD",), INDUSTRY_LAYER: ("BMK", "RAR")}
LAYER_KEYS = {"依据": "basis", "方法": "method", "实践": "practice", "样例": "sample", INDUSTRY_LAYER: "industry"}
TRUST_ADJUSTABLE_LAYERS = tuple(k for k in KNOWLEDGE_LAYERS if k != "依据")   # 依据层须原文核对过，不给放宽或收紧建议
_KIND_LAYER = {"industry": INDUSTRY_LAYER, "golden": "样例", "practice": "实践"}
_TYPE_LAYER = {t: k for k, ts in KNOWLEDGE_LAYERS.items() for t in ts}


def layer_of(doc_type: str, kind: str = "") -> str:
    """条目所在知识层：知识类型优先，其次按类型；未知类型归方法层。"""
    return _KIND_LAYER.get(kind) or _TYPE_LAYER.get(doc_type, "方法")


SLOT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")             # C10 章节槽位键，例 SOC.D5.ch3；C10 落配置后再收紧
# 能力域标签（可多选）
CAPABILITIES = ("管理", "运营", "技术支撑")
# 密级：受限条目只对 visible_roles 中的角色可见
CLASSIFICATIONS = {"internal": "内部", "restricted": "受限"}
# 来源；公司内部制度改造不再逐份填授权编号（A96）
SOURCE_TYPES = {
    "expert": "专家萃取", "project": "项目沉淀", "public": "公开资料", "internal": "公司内部制度改造",
}
# 脱敏状态
DEID_STATUSES = {"pending": "未脱敏", "passed": "已脱敏", "not_needed": "无需脱敏"}
# 可见角色（第一期售前只定义，不开放）
VISIBLE_ROLES = {"consultant": "顾问", "presales": "售前", "admin": "管理员"}
# 依据（L4）的生效状态
REF_STATUSES = {"current": "现行", "upcoming": "即将实施", "repealed": "已废止", "superseded": "已被替代",
                "reference": "参考（无文号公开资料，不作现行依据）"}       # reference：六期 B87

# 版本状态：草稿 → 待审 →（双人审核）→ 已发布；新版本发布后旧版本为“已替代”；下线后为“已下线”
# 自动发布（B10、B11）在候选影子期开启时先为“候选”，达标后晋级为已发布（三期 B24①，app/kb/candidate.py）
VERSION_STATUSES = {
    "draft": "草稿", "in_review": "待审", "rejected": "已退回", "published": "已发布",
    "superseded": "已替代", "retired": "已下线", "candidate": "候选",
}
# 双人审核的两个角色（决策记录 2026-11-08）：知识专家审内容，知识管理员审合规；两人不能是同一人，提交人不能审核
REVIEW_ROLES = {"content": "knowledge_expert", "compliance": "knowledge_admin"}
REVIEW_DECISIONS = {"approve": "通过", "reject": "退回"}

# 复审周期：默认 12 个月，依据类（L4）和过期快的执法案例（ENF）、基准数据（BMK）6 个月
REVIEW_MONTHS_DEFAULT = 12
REVIEW_MONTHS_REF = 6
SHORT_REVIEW_TYPES = ("ENF", "BMK")

# 三期 B15 换号（知识区迁移 k0012）：现行编号是不带分类含义的稳定序号 KB-000123（kb_items.seq 补零 6 位）；
# 旧格式 层级-目录-产品-类型-序号 只剩别名（kb_item_aliases，kind=legacy），由 refs 识别、k0012 回滚时分配
DOC_ID_RE = re.compile(r"^KB-(\d{6})$")
LEGACY_DOC_ID_RE = re.compile(r"^(L[1-5])-([A-Z]{3})-([A-Z]{2,8})-([A-Z]{3})-(\d{3,})$")


class MetaError(ValueError):
    pass


def review_months(layer: str, doc_type: str = "") -> int:
    return REVIEW_MONTHS_REF if layer == "L4" or doc_type in SHORT_REVIEW_TYPES else REVIEW_MONTHS_DEFAULT


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def default_review_date(layer: str, effective: date, doc_type: str = "") -> date:
    return add_months(effective, review_months(layer, doc_type))


def review_start(effective: date | None, ingested: date | None = None) -> date:
    """复审周期起算日（#870）：入库（或最近核对）日起算，生效日只作展示；尚未生效的从生效日起算。

    生效多年的现行法规按生效日算，入库当天就“过了复审日”被判过时，故不按生效日。"""
    start = ingested or date.today()
    return max(start, effective) if effective else start


def format_doc_id(seq: int) -> str:
    return f"KB-{seq:06d}"


def legacy_doc_id_prefix(layer: str, domain: str, product: str, doc_type: str) -> str:
    check_classification(layer, domain, product, doc_type)
    return f"{layer}-{domain}-{product}-{doc_type}-"


def format_legacy_doc_id(layer: str, domain: str, product: str, doc_type: str, seq: int) -> str:
    return f"{legacy_doc_id_prefix(layer, domain, product, doc_type)}{seq:03d}"


def parse_legacy_doc_id(doc_id: str) -> tuple[str, str, str, str, int]:
    m = LEGACY_DOC_ID_RE.match(doc_id)
    if not m:
        raise MetaError(f"旧编号格式不对：{doc_id!r}，应为 层级-目录-产品-类型-序号，例如 L2-OPS-SOC-TPL-007")
    layer, domain, product, doc_type, seq = m.groups()
    check_classification(layer, domain, product, doc_type)
    return layer, domain, product, doc_type, int(seq)


def check_classification(layer: str, domain: str, product: str, doc_type: str) -> None:
    for value, table, name in ((layer, LAYERS, "层级"), (domain, DOMAINS, "一级目录"),
                               (product, PRODUCTS, "服务产品"), (doc_type, DOC_TYPES, "交付物类型")):
        if value not in table:
            raise MetaError(f"{name}取值不对：{value!r}，可选 {', '.join(table)}")


def check_tags(stage: str, capabilities: list[str], industries: list[str]) -> None:
    if stage not in STAGES:
        raise MetaError(f"交付阶段取值不对：{stage!r}，可选 {'、'.join(STAGES)}")
    bad = [c for c in capabilities if c not in CAPABILITIES]
    if bad or not capabilities:
        raise MetaError(f"能力域标签至少选一个，只能是 {'、'.join(CAPABILITIES)}")
    if not industries:
        raise MetaError("适用行业至少填一个；通用的填“通用”")


def check_source(source_type: str, source_detail: str) -> None:
    if source_type not in SOURCE_TYPES:
        raise MetaError(f"来源取值不对：{source_type!r}，可选 {', '.join(SOURCE_TYPES)}")
    # 六期 A96（负责人 2026-12-04）：内部资料整体授权，测试期不卡、不逐份填授权编号；客户撤回与严格保护另由台账照拦


def check_reference(layer: str, ref_document: str, ref_version: str, ref_status: str) -> None:
    """依据（L4）必须写明文件名、版本号和生效状态，Agent 引用时要用（公共规范第 3 节）。"""
    if layer != "L4":
        return
    if not ref_document.strip() or not ref_version.strip():
        raise MetaError("依据类条目必须填写文件名和版本号")
    if ref_status not in REF_STATUSES:
        raise MetaError(f"依据生效状态取值不对：{ref_status!r}，可选 {', '.join(REF_STATUSES)}")


def check_visibility(classification: str, visible_roles: list[str]) -> None:
    if classification not in CLASSIFICATIONS:
        raise MetaError(f"密级取值不对：{classification!r}，可选 {', '.join(CLASSIFICATIONS)}")
    bad = [r for r in visible_roles if r not in VISIBLE_ROLES]
    if bad or not visible_roles:
        raise MetaError(f"可见角色至少选一个，只能是 {', '.join(VISIBLE_ROLES)}")


def derive_kind(doc_type: str, source_type: str) -> str:
    """不填知识类型时的推断：GLD 一律黄金样例；PRACTICE_TYPES 且来源非公开为公司做法；其余通用。"""
    if doc_type == "GLD":
        return "golden"
    if doc_type in PRACTICE_TYPES and source_type != "public":
        return "practice"
    return ""


def check_kind(kind: str, doc_type: str, slot: str) -> None:
    if kind not in KNOWLEDGE_KINDS:
        raise MetaError(f"知识类型只能是 {'、'.join(k for k in KNOWLEDGE_KINDS if k)} 或留空")
    if (kind == "golden") != (doc_type == "GLD"):
        raise MetaError("黄金样例的交付物类型必须是 GLD，GLD 条目的知识类型必须是黄金样例")
    if kind == "industry" and doc_type in ("SRC", "GLD"):
        raise MetaError("行业参考不能作依据原文或黄金样例")
    if kind == "practice" and doc_type not in PRACTICE_TYPES:
        raise MetaError(f"公司做法的交付物类型只能是 {' / '.join(PRACTICE_TYPES)}")
    if slot and not SLOT_RE.match(slot):
        raise MetaError("章节槽位只能是字母、数字、点、下划线、连字符，至多 64 位")
