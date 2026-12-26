"""六期 C2（#917，平台整体设计总成 3.3、建议 1、2）：规则与阈值的页面改动，统一走“负责人审批卡”。

- 可改的只有 knowledge/controls/health_rules_v1.yaml 里登记在 KEYS 的数值项；文件值是缺省，页面改动叠加在上面。
- 存储复用运行层配置的版本表（runtime_config_versions / items，键名加前缀 rule:），不新增表：
  一次改动一个版本，必须写理由，一律进 pending，业务负责人批准后生效，发起人不能批自己的；批准前旧值继续生效。
- 版本只有规则集 r#：文件里的 reconcile.version 为起点，每生效一次改动（含回退）加一；单项只显示“自 r# 起”。
- 审计只记项名、新旧值哈希、版本、理由长度（runtime_config._audit），不记理由原文。
- 生效：runtime_config.sync 追上新版本时调 refresh()，reconcile.load_rules 读取时叠加本进程的覆盖值。
- #1152 D35（54-v4 sens54）：默认保留期（retention.default_months，文件里没有时取 retention.DEFAULT_MONTHS）在
  “交付规则”页签提议，同一套审批卡；缩短是敏感项（卡上标“含敏感项”）。批准后只对新立项生效：立项时把当时的值
  记到 projects.retention_months，登记验收不填月数且合同要点卡没约定时取它；已立项的不受影响。
- #1525 A226（总成 v3.2 7.1“交付规则”、v7 rules-deliv）：任务超时（提醒 / 升级）、回收催办间隔、每日现场场次上限、
  材料截止天数、延期预警两条阈值登记为交付规则项，同一套审批卡；文件里没有时取 DELIVERY_DEFAULTS（与改前写死的值一致）。
  读取处一律经 delivery_value()（worker 与接口进程都按 runtime_config.sync 追到的覆盖值）。默认签署链、公司级角色模板
  是流程结构不是数值，交付规则页签只读展示，项目内在 交付设置 › 团队与转交 维护。
- #1536 A235：项目五灯阈值（每灯黄灯起点 / 红灯起点）登记为交付规则项，同一套审批卡；缺省与改前 health5.THRESH 一致，
  黄灯起点须小于红灯起点；读取见 health_thresholds()，健康卡带当前规则集版本 current_version()。
- #1523 A224 审阅分级默认表（总成 v3.2 7.1、附录 B #10）：交付规则页签按交付件类型（review_tier.D1～D8）
  定签 / 审 / 看 / 免，同一套审批卡；文件里没有 = 按产品配置的 review_profile。降级是敏感项。读取见
  review_tier_default()，交付件当前级别见 app/project/review_tier.py。
"""
from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.yamlx import yaml_load

from ..core.db import utcnow
from ..models.runtime_config import RuntimeConfigItem, RuntimeConfigVersion

PREFIX = "rule:"
APPLIED, PENDING = "applied", "pending"
# 键（yaml 里的点路径）→ (名称, 类型, 下限, 上限)
KEYS: dict[str, tuple[str, type, float, float]] = {
    "reconcile.basis_banner_rate": ("依据层可用率横幅线（%）", int, 0, 100),
    "reconcile.urgency.severity.required": ("缺口权重 · 必需槽位", float, 0.01, 100),
    "reconcile.urgency.severity.optional": ("缺口权重 · 可选槽位", float, 0.01, 100),
    "reconcile.urgency.severity.fallback": ("缺口权重 · 兜底", float, 0.01, 1),
    "reconcile.urgency.hours.依据": ("预估工时 · 依据（小时）", float, 0.01, 100),
    "reconcile.urgency.hours.方法": ("预估工时 · 方法（小时）", float, 0.01, 100),
    "reconcile.urgency.hours.实践": ("预估工时 · 实践（小时）", float, 0.01, 100),
    "reconcile.discovery.window_days": ("零命中聚类看近几天", int, 1, 3650),
    "reconcile.discovery.zero_hit_min": ("同类零命中几次出槽位提议", int, 1, 1000),
    "reconcile.calibration.window_days": ("签字校准看近几天", int, 1, 3650),
    "reconcile.calibration.heavy": ("改动率高于此算改得多", float, 0, 1),
    "reconcile.calibration.light": ("改动率低于此算几乎没改", float, 0, 1),
    "reconcile.calibration.min_samples": ("同章最少样本数", int, 1, 1000),
    "reconcile.calibration.diverge_rate": ("背离占比高于此出校准卡", float, 0, 1),
    "retention.default_months": ("默认保留期（验收后月数）", int, 0, 24),
    "delivery.task_timeout.remind_workdays": ("任务超时 · 提醒（工作日）", int, 1, 20),
    "delivery.task_timeout.escalate_days": ("任务超时 · 升级（天）", int, 1, 60),
    "delivery.chase_interval_days": ("回收催办 · 催收函发出后几天内不再自动拟（天）", int, 1, 30),
    "delivery.onsite_daily_max": ("每日现场场次上限（场）", int, 1, 12),
    "delivery.material_lead_workdays": ("材料截止 · 会议日前几个工作日", int, 0, 20),
    "delivery.delay_warn.deviation_pct": ("延期预警 · 计划偏差超过（%）", int, 1, 100),
    "delivery.delay_warn.meeting_shift_days": ("延期预警 · 任一会议推后超过（天）", int, 1, 60),
    "delivery.expert_sample.rate_pct": ("标准深度签署后知识专家抽检比例（%）", int, 0, 100),
}
# #1536 A235：五灯阈值 灯 → (单位, 缺省黄灯起点, 缺省红灯起点)，与改前 health5.THRESH 一致
HEALTH_AXES: dict[str, tuple[str, int, int]] = {"进度": ("顺延天数", 1, 8), "范围": ("待定变更条数", 1, 3),
                                                "证据": ("未定事实条数", 1, 6), "客户": ("催收逾期项数", 1, 2),
                                                "投入": ("变更工期占合同工期 %", 10, 20)}


def health_keys(axis: str) -> tuple[str, str]:
    return f"delivery.health.{axis}.yellow", f"delivery.health.{axis}.red"


for _a, (_unit, _y, _r) in HEALTH_AXES.items():
    _ky, _kr = health_keys(_a)
    KEYS[_ky] = (f"项目健康 · {_a}灯黄灯起点（{_unit}）", int, 0, 1000)
    KEYS[_kr] = (f"项目健康 · {_a}灯红灯起点（{_unit}）", int, 1, 1000)
RETENTION_KEY = "retention.default_months"
TASK_REMIND_KEY, TASK_ESCALATE_KEY = "delivery.task_timeout.remind_workdays", "delivery.task_timeout.escalate_days"
CHASE_INTERVAL_KEY, ONSITE_DAILY_MAX_KEY = "delivery.chase_interval_days", "delivery.onsite_daily_max"
MATERIAL_LEAD_KEY = "delivery.material_lead_workdays"
DELAY_PCT_KEY, DELAY_SHIFT_KEY = "delivery.delay_warn.deviation_pct", "delivery.delay_warn.meeting_shift_days"
EXPERT_SAMPLE_KEY = "delivery.expert_sample.rate_pct"     # #1308：标准深度签署后抽检比例，统筹 12-26 定默认 10%
# 文件里没有时的缺省：与改前写死的值一致（loops.REMIND_WORKDAYS / ESCALATE_DAYS、materials.CHASE_INTERVAL_DAYS）；
# 场次上限、延期预警取总成 v3.2 第四节、5.7 与 v7 rules-deliv 的值；材料截止天数总成未给数，取 3 个工作日
DELIVERY_DEFAULTS: dict[str, int] = {
    TASK_REMIND_KEY: 3, TASK_ESCALATE_KEY: 7, CHASE_INTERVAL_KEY: 3, ONSITE_DAILY_MAX_KEY: 4,
    MATERIAL_LEAD_KEY: 3, DELAY_PCT_KEY: 20, DELAY_SHIFT_KEY: 3, EXPERT_SAMPLE_KEY: 10,
    **{k: v for _a, (_u, y, r) in HEALTH_AXES.items() for k, v in zip(health_keys(_a), (y, r), strict=True)},
}
DELIVERY_KEYS = {RETENTION_KEY, *DELIVERY_DEFAULTS}   # 交付规则页签的项；其余是知识规则
SHORTEN_SENSITIVE = {RETENTION_KEY, EXPERT_SAMPLE_KEY}        # 改小即为敏感项（对客户的承诺）

# #1523 A224：审阅分级默认表（键 → 交付件类型名；界面不显示内部编号）。值为级名，None = 按产品配置
TIER_KEYS: dict[str, str] = {f"review_tier.{c}": n for c, n in (
    ("D1", "启动包"), ("D2", "调研包"), ("D3", "事实清单"), ("D4", "现状评估报告"), ("D5", "设计方案"),
    ("D6", "制度文件包"), ("D7", "实施路线图"), ("D8", "高层汇报"))}
TIER_ORDER = ("exempt", "glance", "review", "sign")        # 免 < 看 < 审 < 签
TIER_NAMES = {"sign": "签", "review": "审", "glance": "看", "exempt": "免"}

# X21（54-v4）：可写率默认组合（产品 × 行业 × 地域），业务负责人设定、写理由、直接生效并升 r#；空 = 全部 / 近期涉及
DEFAULT_KEYS: dict[str, str] = {"writable_default.product": "产品", "writable_default.industry": "行业",
                                "writable_default.region": "地域"}

_state: dict[str, Any] = {}    # 本进程已生效的覆盖值（键 → 值）
_bumps = 0                     # 本进程已生效的规则改动次数（r# 增量）


class RuleError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


def _get(raw: Mapping[str, Any], path: str) -> Any:
    cur: Any = raw
    for part in path.split("."):
        cur = cur.get(part) if isinstance(cur, Mapping) else None
    return cur


def _set(raw: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    cur = raw
    for part in parts[:-1]:
        cur = cur.setdefault(part, {})
    cur[parts[-1]] = value


def _base_number(raw: Mapping[str, Any]) -> int:
    m = re.fullmatch(r"r(\d+)", str(_get(raw, "reconcile.version") or "r1"))
    return int(m.group(1)) if m else 1


_raw_memo: tuple[tuple[str, int, int], dict[str, Any]] | None = None


def _file_raw() -> dict[str, Any]:
    """规则文件原始内容（补上缺省）。按文件指纹（路径、修改时间、大小）复用，文件改了才重读（#1652：
    “我的任务”每请求读两次任务超时）。返回值各处共用、只读：要改先 overlay()（深拷贝）。"""
    global _raw_memo
    from ..kb.reconcile import RULES_FILE
    from ..products.config import catalog_dir
    from ..project.retention import DEFAULT_MONTHS

    path = catalog_dir() / RULES_FILE
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _raw_memo is not None and _raw_memo[0] == key:
        return _raw_memo[1]
    raw = yaml_load(path.read_text(encoding="utf-8")) or {}
    if _get(raw, RETENTION_KEY) is None:
        _set(raw, RETENTION_KEY, DEFAULT_MONTHS)
    for k, v in DELIVERY_DEFAULTS.items():
        if _get(raw, k) is None:
            _set(raw, k, v)
    _raw_memo = (key, raw)
    return raw


def _sensitive(key: str, value: Any, old: Any) -> bool:
    """改小即敏感（保留期缩短）；值 None = 恢复文件值，按文件值比。"""
    if key in TIER_KEYS:                      # 审阅分级降级即敏感（按产品配置 = 不比）
        new = _get(_file_raw(), key) if value is None else value
        return new in TIER_ORDER and old in TIER_ORDER and TIER_ORDER.index(new) < TIER_ORDER.index(old)
    if key not in SHORTEN_SENSITIVE:
        return False
    new = _get(_file_raw(), key) if value is None else value
    return isinstance(new, int | float) and isinstance(old, int | float) and new < old


def delivery_value(key: str, db: Session | None = None) -> int:
    """当前生效的交付规则值（批准前旧值继续生效）；db 给了先追到库里最新的已生效改动。"""
    if db is not None:
        from . import runtime_config

        runtime_config.sync(db)
    v = _state.get(key)
    if v is None:
        try:
            v = _get(_file_raw(), key)
        except FileNotFoundError:           # 产品目录没有规则文件（如测试用的临时目录）：按缺省，不让业务失败
            v = None
    if v is None:
        from ..project.retention import DEFAULT_MONTHS

        v = DEFAULT_MONTHS if key == RETENTION_KEY else DELIVERY_DEFAULTS[key]
    return int(v)


def health_thresholds(db: Session | None = None) -> dict[str, tuple[int, int]]:
    """项目五灯阈值：灯 → (黄灯起点, 红灯起点)（#1536）。"""
    return {a: (delivery_value(health_keys(a)[0], db), delivery_value(health_keys(a)[1], db)) for a in HEALTH_AXES}


def current_version() -> str:
    """本进程当前规则集 r#（文件起点 + 已生效改动次数）；规则文件缺失时按 r1 起。"""
    try:
        base = _base_number(_file_raw())
    except FileNotFoundError:
        base = 1
    return f"r{base + _bumps}"


def default_retention_months(db: Session | None = None) -> int:
    """当前生效的默认保留期（月）；立项时记到项目上。"""
    return delivery_value(RETENTION_KEY, db)


def task_timeouts(db: Session | None = None) -> tuple[int, int]:
    """任务超时：（几个工作日未处理提醒，几天未处理升级）。确认卡、知识待办、缺口派单共用。"""
    return delivery_value(TASK_REMIND_KEY, db), delivery_value(TASK_ESCALATE_KEY, db)


def review_tier_default(code: str, db: Session | None = None) -> str | None:
    """审阅分级默认表里某类交付件的级名（#1523）；没设 = None（按产品配置）。"""
    if db is not None:
        from . import runtime_config

        runtime_config.sync(db)
    key = f"review_tier.{code}"
    v = _state.get(key)
    if v is None:
        try:
            v = _get(_file_raw(), key)
        except FileNotFoundError:
            v = None
    return v if v in TIER_ORDER else None


def overlay(raw: Mapping[str, Any], state: Mapping[str, Any] | None = None, bumps: int | None = None) -> dict:
    """把覆盖值叠到 yaml 原始内容上，并把 reconcile.version 换成规则集当前 r#。"""
    state = _state if state is None else state
    bumps = _bumps if bumps is None else bumps
    out = copy.deepcopy(dict(raw))
    for k, v in state.items():
        _set(out, k, v)
    if bumps:
        _set(out, "reconcile.version", f"r{_base_number(raw) + bumps}")
    return out


def _rule_versions(db: Session, status: str | None = APPLIED) -> list[RuntimeConfigVersion]:
    q = (select(RuntimeConfigVersion).where(RuntimeConfigVersion.id.in_(
        select(RuntimeConfigItem.version_id).where(RuntimeConfigItem.key.like(PREFIX + "%"))))
         .order_by(RuntimeConfigVersion.id))
    if status:
        q = q.where(RuntimeConfigVersion.status == status)
    return list(db.scalars(q))


def _items(db: Session, version_ids: list[int]) -> dict[int, list[RuntimeConfigItem]]:
    out: dict[int, list[RuntimeConfigItem]] = {}
    if version_ids:
        for i in db.scalars(select(RuntimeConfigItem).where(RuntimeConfigItem.version_id.in_(version_ids))
                            .order_by(RuntimeConfigItem.id)):
            out.setdefault(i.version_id, []).append(i)
    return out


def _replay(db: Session, upto: int | None = None) -> tuple[dict[str, Any], int, dict[str, int]]:
    """按版本号叠加已生效的规则改动：返回（覆盖值，生效次数，键 → 最后一次改它的是第几次）。"""
    versions = [v for v in _rule_versions(db) if upto is None or v.id <= upto]
    items = _items(db, [v.id for v in versions])
    state: dict[str, Any] = {}
    since: dict[str, int] = {}
    for n, v in enumerate(versions, start=1):
        for i in items.get(v.id, []):
            key = i.key[len(PREFIX):]
            since[key] = n
            if i.value is None:
                state.pop(key, None)
            else:
                state[key] = i.value
    return state, len(versions), since


def refresh(db: Session) -> None:
    """runtime_config.sync 追上新版本时调用：把本进程的规则覆盖值追到库里最新。"""
    global _bumps
    state, n, _ = _replay(db)
    _state.clear()
    _state.update(state)
    _bumps = n


def reset_process_state() -> None:
    global _bumps
    _state.clear()
    _bumps = 0


def _label(key: str) -> str:
    if key in KEYS:
        return KEYS[key][0]
    if key in TIER_KEYS:
        return f"审阅分级 · {TIER_KEYS[key]}"
    return f"可写率默认组合 · {DEFAULT_KEYS[key]}" if key in DEFAULT_KEYS else key


def _validate(path: str, value: Any) -> Any:
    if path in TIER_KEYS:
        if value is not None and value not in TIER_ORDER:
            raise RuleError(422, f"“{_label(path)}”须为 签 / 审 / 看 / 免 之一（sign / review / glance / exempt）")
        return value
    if path not in KEYS:
        raise RuleError(422, f"{path} 不是可在页面修改的规则项")
    if value is None:
        return None
    name, typ, lo, hi = KEYS[path]
    if isinstance(value, bool) or not isinstance(value, int | float) or (typ is int and int(value) != value):
        raise RuleError(422, f"“{name}”须为{'整数' if typ is int else '数值'}")
    value = typ(value)
    if not lo <= value <= hi:
        raise RuleError(422, f"“{name}”须在 {lo:g}～{hi:g} 之间")
    return value


def _check_parses(raw: Mapping[str, Any]) -> None:
    from ..kb.reconcile import parse_rules

    remind, escalate = _get(raw, TASK_REMIND_KEY), _get(raw, TASK_ESCALATE_KEY)
    if isinstance(remind, int) and isinstance(escalate, int) and escalate <= remind:
        raise RuleError(422, "改后规则不成立：任务超时的升级天数须大于提醒工作日数")
    for a in HEALTH_AXES:
        y, r = (_get(raw, k) for k in health_keys(a))
        if isinstance(y, int) and isinstance(r, int) and y >= r:
            raise RuleError(422, f"改后规则不成立：项目健康“{a}”灯的黄灯起点须小于红灯起点")

    try:
        parse_rules(raw)
    except ValueError as e:
        raise RuleError(422, f"改后规则不成立：{e}") from None


def _create(db: Session, actor: str, reason: str, changes: dict[str, Any], rollback_to: int | None) -> RuntimeConfigVersion:
    from . import runtime_config

    reason = (reason or "").strip()
    if not reason:
        raise RuleError(422, "改动规则必须填写理由")
    if not changes:
        raise RuleError(422, "没有要改动的规则")
    runtime_config.sync(db)
    raw = _file_raw()
    current = overlay(raw)
    candidate = copy.deepcopy(current)
    for k, v in changes.items():
        _set(candidate, k, _get(raw, k) if v is None else v)
    _check_parses(candidate)
    v = RuntimeConfigVersion(reason=reason[:500], status=PENDING, needs_confirm=True, requested_by=actor,
                             rollback_to=rollback_to)
    db.add(v)
    db.flush()
    items = [RuntimeConfigItem(version_id=v.id, key=PREFIX + k, value=val, old_value=_get(current, k))
             for k, val in sorted(changes.items())]
    db.add_all(items)
    db.commit()
    runtime_config._audit(db, actor, "config.rules.propose" if rollback_to is None else "config.rules.rollback", v, items)
    return v


def propose(db: Session, actor: str, reason: str, values: dict[str, Any]) -> RuntimeConfigVersion:
    """提议改规则；值为 None 表示恢复文件里的值。一律等负责人审批。"""
    return _create(db, actor, reason, {k: _validate(k, val) for k, val in (values or {}).items()}, None)


def rollback(db: Session, actor: str, reason: str, to_version: int) -> RuntimeConfigVersion:
    """回退到某次已生效改动之后的状态（0 = 全部恢复文件值）；同样生成审批卡，批准后升 r#。"""
    if to_version and to_version not in {v.id for v in _rule_versions(db)}:
        raise RuleError(404, "只能回退到已生效的规则版本")
    want, _, _ = _replay(db, to_version)
    now, _, _ = _replay(db)
    changes = {k: want.get(k) for k in set(want) | set(now) if want.get(k) != now.get(k)}
    if not changes:
        raise RuleError(409, "当前规则已经与该版本一致")
    return _create(db, actor, reason, changes, to_version)


def writable_default(db: Session | None = None) -> dict[str, str]:
    """可写率默认组合（健康总览首屏用）；空串 = 全部产品 / 近期涉及的行业、地域。"""
    if db is not None:
        from . import runtime_config

        runtime_config.sync(db)
    return {k.split(".", 1)[1]: str(_state.get(k) or "") for k in DEFAULT_KEYS}


def set_writable_default(db: Session, actor: str, reason: str, combo: Mapping[str, str]) -> RuntimeConfigVersion:
    """业务负责人设定可写率默认组合：写理由、直接生效（不另出审批卡）、升 r#、进审计。"""
    from ..project import configs
    from . import runtime_config

    reason = (reason or "").strip()
    if not reason:
        raise RuleError(422, "设定默认组合必须填写理由")
    want = {f"writable_default.{k}": str(combo.get(k) or "").strip() for k in ("product", "industry", "region")}
    if want["writable_default.product"] and want["writable_default.product"] not in {p["code"] for p in configs.options()}:
        raise RuleError(422, "产品不在产品目录里")
    if any(len(v) > 32 for v in want.values()):
        raise RuleError(422, "行业、地域不超过 32 字")
    runtime_config.sync(db)
    cur = {k: str(_state.get(k) or "") for k in DEFAULT_KEYS}
    changes = {k: (v or None) for k, v in want.items() if v != cur[k]}
    if not changes:
        raise RuleError(409, "默认组合与现值相同")
    now = utcnow()
    v = RuntimeConfigVersion(reason=reason[:500], status=APPLIED, needs_confirm=False, requested_by=actor,
                             decided_by=actor, decided_at=now)
    db.add(v)
    db.flush()
    items = [RuntimeConfigItem(version_id=v.id, key=PREFIX + k, value=val, old_value=cur[k] or None)
             for k, val in sorted(changes.items())]
    db.add_all(items)
    db.commit()
    runtime_config.sync(db)
    runtime_config._audit(db, actor, "config.rules.writable_default", v, items)
    return v


def is_rule_version(db: Session, version_id: int) -> bool:
    return db.scalar(select(RuntimeConfigItem.id).where(RuntimeConfigItem.version_id == version_id,
                                                        RuntimeConfigItem.key.like(PREFIX + "%")).limit(1)) is not None


def view(db: Session) -> dict:
    """规则与阈值页：当前 r#、每项现值 / 文件值 / 自 r# 起、待审批的提议、生效历史（新的在前）。"""
    from . import runtime_config

    runtime_config.sync(db)
    raw = _file_raw()
    base = _base_number(raw)
    state, n, since = _replay(db)
    cur = overlay(raw, state, n)
    items = [{"key": k, "label": name, "value": _get(cur, k), "default": _get(raw, k),
              "group": "delivery" if k in DELIVERY_KEYS else "kb",
              "since": f"r{base + since[k]}" if k in since and k in state else ""}
             for k, (name, *_rest) in KEYS.items()]
    items += [{"key": k, "label": _label(k), "value": _get(cur, k), "default": _get(raw, k), "group": "delivery",
               "options": [{"value": t, "label": TIER_NAMES[t]} for t in reversed(TIER_ORDER)],
               "since": f"r{base + since[k]}" if k in since and k in state else ""} for k in TIER_KEYS]
    applied = _rule_versions(db)
    ruleset = {v.id: f"r{base + i}" for i, v in enumerate(applied, start=1)}
    recent = _rule_versions(db, status=None)[-50:]
    its = _items(db, [v.id for v in recent])

    def card(v: RuntimeConfigVersion) -> dict:
        return {"id": v.id, "status": v.status, "reason": v.reason, "requested_by": v.requested_by,
                "decided_by": v.decided_by, "created_at": v.created_at, "decided_at": v.decided_at,
                "rollback_to": v.rollback_to, "ruleset": ruleset.get(v.id, ""),
                "items": [{"key": i.key[len(PREFIX):], "label": _label(i.key[len(PREFIX):]),
                           "value": i.value, "old_value": i.old_value,
                           "sensitive": _sensitive(i.key[len(PREFIX):], i.value, i.old_value)}
                          for i in its.get(v.id, [])]}

    combo = {k.split(".", 1)[1]: str(state.get(k) or "") for k in DEFAULT_KEYS}
    return {"version": str(_get(cur, "reconcile.version") or ""), "file_version": f"r{base}", "items": items,
            "writable_default": combo,
            "pending": [card(v) for v in recent if v.status == PENDING],
            "history": [card(v) for v in reversed(recent) if v.status != PENDING]}


def pending_cards(db: Session) -> list[dict]:
    """负责人审批卡：所有待审批的规则改动、运行层敏感项改动（须二次确认的）、角色授予与本体升版，先来的在前。"""
    from . import eval_gate, owner_gate

    versions = list(db.scalars(select(RuntimeConfigVersion).where(RuntimeConfigVersion.status == PENDING,
                                                                  RuntimeConfigVersion.needs_confirm.is_(True))
                               .order_by(RuntimeConfigVersion.id)))
    its = _items(db, [v.id for v in versions])
    out = []
    for v in versions:
        rows = its.get(v.id, [])
        if rows and rows[0].key.startswith(owner_gate.PREFIXES):          # #1238：角色授予、本体升版
            out.append({"id": v.id, **owner_gate.card(db, v), "reason": v.reason, "requested_by": v.requested_by,
                        "created_at": v.created_at, "eval_gate": ""})
            continue
        rule = any(i.key.startswith(PREFIX) for i in rows)
        items = []
        for i in rows:
            key = i.key[len(PREFIX):] if rule else i.key
            items.append({"key": key, "label": _label(key) if rule else key,
                          "value": i.value, "old_value": i.old_value,
                          "sensitive": rule and _sensitive(key, i.value, i.old_value)})
        gate = "" if rule else eval_gate.passed_for(db, v.id) or ""
        sens = "（含敏感项）" if any(x["sensitive"] for x in items) else ""
        out.append({"id": v.id, "kind": "rules" if rule else "runtime",
                    "title": ("规则与阈值" if rule else "运行层敏感项") + ("回退" if v.rollback_to is not None else "改动")
                    + sens,
                    "reason": v.reason, "requested_by": v.requested_by, "created_at": v.created_at,
                    "items": items, "eval_gate": gate})
    return out


def decide(db: Session, actor: str, version_id: int, approve: bool) -> RuntimeConfigVersion:
    """负责人审批（批准生效 / 驳回）；规则改动、运行层敏感项、角色授予、本体升版同一入口。"""
    from . import owner_gate, runtime_config

    v = db.get(RuntimeConfigVersion, version_id)
    if v is None or not v.needs_confirm:
        raise RuleError(404, "审批卡不存在")
    if owner_gate.kind_of(db, version_id):
        try:
            return owner_gate.decide(db, actor, version_id, approve)
        except owner_gate.GateError as e:
            raise RuleError(e.status, e.message) from None
    if not is_rule_version(db, version_id):
        try:
            return runtime_config.decide(db, actor, version_id, approve)
        except runtime_config.ConfigError as e:
            raise RuleError(e.status, e.message) from None
    if v.status != PENDING:
        raise RuleError(409, "该审批卡已处理")
    if v.requested_by == actor:
        raise RuleError(403, "发起人不能审批自己提的改动，请由另一位业务负责人审批")
    v.status, v.decided_by, v.decided_at = (APPLIED if approve else "rejected"), actor, utcnow()
    db.commit()
    runtime_config.sync(db)
    items = list(db.scalars(select(RuntimeConfigItem).where(RuntimeConfigItem.version_id == v.id)))
    runtime_config._audit(db, actor, "config.rules.approve" if approve else "config.rules.reject", v, items)
    return v
