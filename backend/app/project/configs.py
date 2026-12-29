"""立项与项目配置快照（二期 A3，docs/接口约定.md 第四节）。

- 立项（命令行 create-project、网页 POST /api/projects）只经 create()：选一个 ready 的产品、勾 0 个或多个它允许的
  模块、必须定档、指定首位项目经理；平台把合并后的完整配置（config.compose）存进 project_configs，
  交付件按快照建（不再固定 D1～D8）。快照立项后不变，二期不提供“升级到新配置”。
- 交付链、门禁、检索、提示词只读快照（snapshot()），不读当前配置文件。
- 一期已有项目没有快照行：后端启动时按当前 products/soc.yaml、无模块补建（backfill，与 v1.0 行为一致，
  A2 测试逐字核对），补建进审计。迁移 0032 只建表，不依赖配置文件能否读出。
- 审计只记代号、档位、产品、模块和版本，不记行业以外的项目信息。
"""
from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import Text, cast, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core import clock
from ..core import audit
from ..core.permissions import BUSINESS_ROLES, roles_of
from ..models import Deliverable, Project, ProjectConfig, ProjectMember, User
from ..products import config, packs, readiness

PROJECT_CODE = re.compile(r"^[A-Z]{2,8}-[A-Z0-9]{1,6}$")
TIERS = {"standard": "标准保护", "strict": "严格保护"}
# 组织类型（4A v4.0 §7.2 埋点）：经验和评测按组织类型分层；可不填
ORG_TYPES = {"central_soe": "央企", "local_soe": "地方国企", "private": "民营企业", "foreign": "外资企业",
             "government": "政府机关", "institution": "事业单位", "other": "其他"}


class CreateError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


DEPTHS = ("standard", "deep")   # 六期 #1128 咨询档位，名称与对照条见 app/project/depth.py
_CACHE = "project_configs"   # prefetch() 放进 db.info 的快照（项目 id → 解析后的快照，没有快照行的记 None）
# #1652：进程级解析缓存 项目 id → (快照原文, 解析结果)。组合视图约三成耗时在逐项目解析快照 JSON；
# 原文没变就复用上次的解析结果（只读，调用方不得修改），改档位等写入后原文变了自然重新解析。
_PARSED: dict[int, tuple[str, Any]] = {}
_PARSED_MAX = 5000


def _parse(raw: str) -> Any:
    return json.loads(raw)


def _row(db: Session, project: Project) -> ProjectConfig | None:
    return db.scalar(select(ProjectConfig).where(ProjectConfig.project_id == project.id))


def prefetch(db: Session, project_ids: list[int]) -> None:
    """六期 #1115：列表接口一次取齐各项目的快照，免得逐项目查（N+1）；#1652 只取原文，原文没变不重新解析。"""
    cache = db.info.setdefault(_CACHE, {})
    todo = [i for i in set(project_ids) if i not in cache]
    if not todo:
        return
    cache.update(dict.fromkeys(todo))           # 没有快照行的（一期项目、测试数据）也记下，不再逐个查
    if len(_PARSED) > _PARSED_MAX:
        _PARSED.clear()
    for pid, raw in db.execute(select(ProjectConfig.project_id, cast(ProjectConfig.snapshot, Text))
                               .where(ProjectConfig.project_id.in_(todo))):
        raw = raw or "{}"
        hit = _PARSED.get(pid)
        if hit is None or hit[0] != raw:
            hit = _PARSED[pid] = (raw, _parse(raw))
        cache[pid] = hit[1] if hit[1] is not None else {}


def _store(db: Session, project: Project, snap: dict[str, Any], by: str) -> ProjectConfig:
    row = ProjectConfig(project_id=project.id, product=snap["product"], modules=[m["code"] for m in snap["modules"]],
                        product_version=snap["product_version"],
                        module_versions={m["code"]: m["version"] for m in snap["modules"]}, snapshot=snap,
                        created_by=by)
    db.add(row)
    db.info.get(_CACHE, {}).pop(project.id, None)
    return row


def backfill(db: Session) -> int:
    """后端启动时：没有快照的项目（一期项目、演示数据）按 SOC、无模块补建，返回补建个数。

    配置有问题时不补（日志和 catalog-check 会报），读快照时临时按当前配置现算，修好后下次启动补上。
    """
    missing = db.scalars(select(Project).where(~Project.id.in_(select(ProjectConfig.project_id)))).all()
    if not missing:
        return 0
    try:
        snap = config.compose_codes(config.DEFAULT_PRODUCT)
    except config.CatalogError:
        return 0
    for p in missing:
        _store(db, p, snap, "platform")
    try:
        db.commit()
    except IntegrityError:                              # 两个后端进程同时启动：另一个已补
        db.rollback()
        return 0
    audit.record(db, actor="platform", action="project.config_backfill", result="allowed", count=len(missing),
                 product=snap["product"], version=snap["product_version"])
    return len(missing)


def snapshot(db: Session, project: Project) -> dict[str, Any]:
    """项目的配置快照。还没补建快照的项目按当前 SOC、无模块现算（不写库）。配置有问题抛 config.CatalogError。"""
    cache = db.info.get(_CACHE, {})
    if project.id in cache:
        snap = cache[project.id]
    else:
        row = _row(db, project)
        snap = None if row is None else row.snapshot
    if snap is None:
        return config.compose_codes(config.DEFAULT_PRODUCT)
    return config.check_snapshot(snap)


def product(db: Session, project: Project) -> str:
    """项目的产品代号（SOC / IRE …）；配置坏了返回空串。"""
    try:
        return str(snapshot(db, project).get("product") or "")
    except config.CatalogError:
        return ""


def info(db: Session, project: Project) -> dict[str, Any]:
    """项目接口返回体里的产品信息；配置坏了不影响看项目。"""
    try:
        snap = snapshot(db, project)
    except config.CatalogError:
        return {"product": "", "product_name": "", "modules": [], "product_version": "", "expert_pending": [],
                "depth": "standard", "template_pack": None}
    return {"product": snap["product"], "product_name": snap["product_name"],
            "modules": [{"code": m["code"], "name": m["name"]} for m in snap["modules"]],
            "product_version": snap["product_version"],
            "expert_pending": list(snap.get("expert_pending", [])),     # 公开方法版待专家复核的产品、模块代号
            "depth": snap.get("depth") if snap.get("depth") in DEPTHS else "standard",   # 六期 #1128 咨询档位
            "template_pack": snap.get("template_pack")}   # 六期 A218：立项时套用的产品模板包 {product, version}


def options() -> list[dict[str, Any]]:
    """立项可选的产品和模块（配置有问题时不能立项，返回空）。

    草稿产品也列出、ready=false，界面灰显“筹备中”，不带模块，立项仍只收 ready 的。
    六期 A19：每个产品带就绪自检 readiness（规则与阈值 › 产品与模块配置的“就绪”列）。"""
    cat = config.catalog()
    if cat.problems:
        return []
    out = []
    for p in sorted(cat.products.values(), key=lambda x: (x.status != "ready", x.code)):
        ready = p.status == "ready"
        mods = [cat.modules[c] for c in p.modules if ready and c in cat.modules and cat.modules[c].status == "ready"]
        out.append({"code": p.code, "name": p.name, "version": p.version, "ready": ready,
                    "expert_review": p.expert_review,
                    "template_pack": packs.default_for(p.code) if ready else None,   # 六期 A218：新立项默认套用版
                    "deliverables": [{"code": d.code, "title": d.title} for d in p.deliverables],
                    "modules": [{"code": m.code, "name": m.name, "expert_review": m.expert_review} for m in mods],
                    "readiness": readiness.summary(readiness.check(p, problems=cat.problems)),
                    **_fieldlist(p)})
    return out


BASELINE_FLOW = "知识管理员审 → 业务负责人批"
# #2043：升版候选卡（owner_gate TPL）的 kind → 产品基线类别；全景字段清单、报告段落等不算基线候选
BASELINE_CANDIDATE_KINDS = {"题库": "问卷", "提纲题": "问卷", "资料清单": "资料清单", "观察项": "观察清单"}
_TARGET_CODE = re.compile(r"[A-Za-z0-9]+")


def baseline_candidates(db: Session) -> dict[tuple[str, str], int]:
    """待审批的产品基线升版候选卡数，按 (产品代号, 基线类别)；产品代号取 target 开头的代号。只给计数，不带正文。"""
    from ..models import RuntimeConfigItem, RuntimeConfigVersion
    from ..services import owner_gate

    out: dict[tuple[str, str], int] = {}
    for (v,) in db.execute(select(RuntimeConfigItem.value)
                           .join(RuntimeConfigVersion, RuntimeConfigVersion.id == RuntimeConfigItem.version_id)
                           .where(RuntimeConfigVersion.status == owner_gate.PENDING,
                                  RuntimeConfigItem.key.like(owner_gate.TPL + "%"))):
        d = v or {}
        kind = BASELINE_CANDIDATE_KINDS.get(str(d.get("kind") or ""))
        m = _TARGET_CODE.match(str(d.get("target") or ""))
        if kind and m:
            key = (m.group(0).upper(), kind)
            out[key] = out.get(key, 0) + 1
    return out


def with_candidates(products: list[dict[str, Any]], counts: dict[tuple[str, str], int]) -> list[dict[str, Any]]:
    """产品基线表“候选”列：有待审候选时一句话（“改动 n 处 · 审核中”），无则空串。"""
    for p in products:
        for b in p.get("baselines") or []:
            n = counts.get((p["code"], b["kind"]), 0)
            b["candidate"] = f"改动 {n} 处 · 审核中" if n else ""
    return products


def _fieldlist(p: config.Product) -> dict[str, Any]:
    """A234（#1534）：全景字段清单（产品 × 9 维度）与产品基线（问卷、资料清单、观察清单，版本随产品配置）。"""
    from . import facts

    m = facts.matrix(p.code)
    inputs = (p.raw or {}).get("inputs") or {}
    mats = [x for x in inputs.get("materials") or [] if isinstance(x, dict)]
    q = inputs.get("questionnaire") or {}
    base = [{"kind": "问卷", "items": q.get("max_questions") if isinstance(q, dict) else None},
            {"kind": "资料清单", "items": len(mats) if mats else None,
             "required": sum(1 for x in mats if x.get("required"))},
            {"kind": "观察清单", "items": None}]      # 现场要看项随题库生成，无单独条数
    return {"facts": m, "facts_total": sum(d["count"] for d in m),
            "baselines": [{**b, "version": p.version, "flow": BASELINE_FLOW} for b in base]}


def create(db: Session, *, actor: str, code: str, tier: str, manager: User | None, product: str,
           modules: list[str] | tuple[str, ...] = (), industry: str = "", weeks: int = 12,
           service: str = "", org_type: str = "", intake: bool = False, early_start: bool = False,
           depth: str = "standard", practice: bool = False, predecessor: str = "",
           creator: User | None = None) -> Project:
    """立项。成功时已提交；失败抛 CreateError，不写库。practice 只给练习项目（app/project/practice.py）用。"""
    code = code.strip().upper()
    if code.startswith("PRACTICE-") != practice:    # 六期 #1251：PRACTICE- 前缀留给练习项目
        raise CreateError(422, "项目代号不能以 PRACTICE- 开头（留给练习项目）")
    if not PROJECT_CODE.match(code):
        raise CreateError(422, "项目代号格式为“字母-字母或数字”，如 BANK-D、GRID-B2；只用客户代号，不写客户真实名称")
    if tier not in TIERS:
        raise CreateError(422, "必须定档：standard 标准保护或 strict 严格保护")
    if depth not in DEPTHS:                         # 六期 #1128 咨询档位（工序树、报价估算），与数据保护档 tier 无关
        raise CreateError(422, "咨询档位只能选：standard（标准）或 deep（深度）")
    if not 1 <= weeks <= 104:
        raise CreateError(422, "计划周数应在 1～104 之间")
    org_type = (org_type or "").strip()
    if org_type and org_type not in ORG_TYPES:
        raise CreateError(422, "组织类型只能取：" + "、".join(f"{k}（{v}）" for k, v in ORG_TYPES.items()))
    if db.scalar(select(Project.id).where(Project.code == code)) is not None:
        raise CreateError(409, f"项目 {code} 已存在（代号不复用，已删除的项目也占用代号）")
    if manager is None or not manager.is_active or not roles_of(db, manager.id) & BUSINESS_ROLES:
        raise CreateError(422, "项目经理必须是启用状态、持业务角色（顾问、业务负责人、知识专家、知识管理员）的用户")
    try:
        snap = config.compose_codes(product.strip().upper(), [m.strip().upper() for m in modules], industry)
    except config.CatalogError as e:
        raise CreateError(422, f"不能按这个产品立项：{e}") from e
    snap = {**snap, "depth": depth,
            "template_pack": packs.default_for(snap["product"])}   # 六期 A218：只记版本号，不存副本
    if predecessor.strip():                          # #1299：承接上一期项目，只记代号（app/project/carryover.py）
        from . import carryover

        try:
            snap["predecessor"] = carryover.resolve(db, creator or manager, predecessor)
        except ValueError as e:
            raise CreateError(422, str(e)) from None
    from ..services import rule_set

    p = Project(code=code, service=(service.strip() or snap["product_name"])[:64], industry=industry.strip()[:32],
                tier=tier, total_weeks=weeks, org_type=org_type,
                retention_months=rule_set.default_retention_months(db))   # #1152 D35：只对新立项生效
    if intake or early_start:                       # 四期 A32 新立项流程：授权台账生效，经验积累默认未同意
        p.intake, p.flowback_allowed = True, False
        if early_start:
            p.early_start_on = clock.today()
    p.deliverables = [Deliverable(code=d["code"], title=d["title"], status="not_started")
                      for d in snap["deliverables"]]
    db.add(p)
    db.flush()
    _store(db, p, snap, actor)
    db.add(ProjectMember(project_id=p.id, user_id=manager.id, project_role="manager", added_by=actor))
    db.commit()
    audit.record(db, actor=actor, action="project.create", result="allowed", project_code=code, tier=tier,
                 manager=manager.username, product=snap["product"], modules=[m["code"] for m in snap["modules"]],
                 version=snap["product_version"], org_type=org_type or None, intake=p.intake or None,
                 early_start=bool(p.early_start_on) or None, depth=depth,
                 industry_pack=(snap.get("industry") or {}).get("code"))
    if snap.get("predecessor"):
        from . import carryover

        carryover.record_at_create(db, actor, p, snap["predecessor"])
    return p
