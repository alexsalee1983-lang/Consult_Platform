"""六期 A19 产品工厂第一刀：就绪自检（docs/产品工厂范围稿.md 3.1）。

回答“这个产品还缺什么”：逐项查走查第 2、5～9、11、12 步的文件与配置，纯函数、只读文件，不碰数据库。
product-new 生成的占位文件（带“产品工厂占位”标记）按缺算。
第 1、3、4 步（配置格式、模块互相声明、链步骤 Agent）已由 catalog-check 覆盖，这里只引用其问题清单。
级别：必需（缺了会静默降级或进不了回归）/ 建议（运行层配置，缺了看板显示“未校准”、认可派不出去）。
范围稿 3.3：代码里写死 SOC/IRE 的默认值（HARDCODED）不覆盖本产品时，以建议项报出位置，不在这里改。
出口：命令行 product-check、GET /api/catalog/products 的 readiness 字段。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.core.yamlx import yaml_load

from ..core.config import get_settings
from ..kb import meta
from . import config

REQUIRED, SUGGESTED = "必需", "建议"
_PRODUCT_SECTION = re.compile(r"^## 产品：\s*(\S+)", re.M)


@dataclass(frozen=True)
class Item:
    name: str
    level: str
    ok: bool
    missing: list[str] = field(default_factory=list)   # 缺的文件路径、字段或配置项


@lru_cache(maxsize=32)
def _yaml(path: str, mtime: float) -> Any:
    return yaml_load(Path(path).read_text(encoding="utf-8"))


def _load(path: Path) -> Any:
    try:
        return _yaml(str(path), path.stat().st_mtime)
    except (OSError, yaml.YAMLError):
        return None


@lru_cache(maxsize=64)
def _sections(path: str, mtime: float) -> frozenset[str]:
    return frozenset(_PRODUCT_SECTION.findall(Path(path).read_text(encoding="utf-8")))


def _agent_gaps(code: str, agents: Path) -> list[str]:
    """有“## 产品：”段的角色 md（按产品裁剪的那几个）都要有本产品的段；没有产品段的角色不要求。"""
    out = []
    for f in sorted((agents / "roles").glob("*.md")):
        codes = _sections(str(f), f.stat().st_mtime) - {"未就绪"}
        if codes and code not in codes:
            out.append(f.name)
    return out


def _controls(code: str, base: Path) -> int:
    data = _load(base / "knowledge" / "controls" / "v0.yaml")
    rows = data.get("controls") if isinstance(data, dict) else None
    return sum(1 for r in rows or [] if isinstance(r, dict) and r.get("product") == code)


def _placeholder(p: Path) -> bool:
    """product-new 生成的占位文件（带 scaffold.PLACEHOLDER 标记）算还缺。"""
    from .scaffold import PLACEHOLDER

    try:
        return PLACEHOLDER in p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False


def _material(name: str, rel: str, base: Path) -> Item:
    """虚拟客户素材目录：有一份不是占位的文件才算有。"""
    d = base / rel
    ok = d.is_dir() and any(f.is_file() and not _placeholder(f) for f in d.iterdir())
    placeholder = d.is_dir() and any(_placeholder(f) for f in d.iterdir() if f.is_file())
    return Item(name, REQUIRED, ok, [] if ok else [rel + ("（占位，待补）" if placeholder else "")])


def _file(name: str, rel: str, base: Path) -> Item:
    p = base / rel
    if not p.is_file():
        return Item(name, REQUIRED, False, [rel])
    if _placeholder(p):
        return Item(name, REQUIRED, False, [f"{rel}（占位，待补）"])
    return Item(name, REQUIRED, True)


def _codes(setting: str, sep: str) -> set[str]:
    """运行层配置里出现的产品代号：KB_SIGNOFF_OWNERS 的“SOC:zj1”、KB_WRITABLE_TARGETS 的“SOC·银行=0.7”、BASELINE_PROJECTS 的“SOC-BASE”。"""
    out = set()
    for part in setting.split(","):
        head = re.split(sep, part.strip(), maxsplit=1)[0].strip().upper()
        if head:
            out.add(head)
    return out


HARDCODED = (   # (位置说明, 模块, 常量名)：只报不改
    ("app/services/indicators_v4.py PRODUCTS（产品目录读不出时看板的退回格子）", "indicators_v4", "PRODUCTS"),
    ("app/services/automation_ledger.py LIFETIME_PRODUCTS（验收“单项目全周期人工次数”只统计这些产品）",
     "automation_ledger", "LIFETIME_PRODUCTS"),
)


def _hardcoded_gaps(code: str) -> list[str]:
    from importlib import import_module

    return [where for where, mod, name in HARDCODED
            if code not in getattr(import_module(f"app.services.{mod}"), name)]


def check(prod: config.Product, *, base: Path | None = None, agents: Path | None = None,
          problems: list[str] | None = None) -> list[Item]:
    """逐项自检；base 为 products/、knowledge/ 所在目录，agents 为 Agent md 目录，problems 为 catalog-check 的问题。"""
    from ..agents import registry

    base = base or config.catalog_dir()
    agents = agents or registry.agents_dir()
    code, stem = prod.code, prod.code.lower()
    probs = list(problems or [])
    raw_out = prod.raw.get("outputs")
    outputs: dict[str, Any] = raw_out if isinstance(raw_out, dict) else {}
    want = [d.code for d in prod.deliverables] + ["closeout"]
    agent_gaps = _agent_gaps(code, agents)
    vc = f"knowledge/virtual-clients/{stem}/"
    s = get_settings()
    n_controls = _controls(code, base)
    items = [
        Item("配置校验", REQUIRED, not probs, probs[:10]),
        Item("知识元数据登记", REQUIRED, code in meta.PRODUCTS, [] if code in meta.PRODUCTS else ["app/kb/meta.py PRODUCTS"]),
        Item("Agent 产品段", REQUIRED, not agent_gaps, agent_gaps),
        Item("控制项", REQUIRED, n_controls > 0,
             [] if n_controls else [f"knowledge/controls/v0.yaml（product: {code}）"]),
        _file("调研题库", f"knowledge/question_bank/{stem}.yaml", base),
        _file("合同检查", f"products/contract/{stem}.yaml", base),
        Item("输出包", REQUIRED, all(k in outputs for k in want), [k for k in want if k not in outputs]),
        _material("虚拟客户素材", vc, base),
    ]
    for name, key, value, sep in (("槽位认可专家", "KB_SIGNOFF_OWNERS", s.kb_signoff_owners, ":"),
                                  ("可写率目标", "KB_WRITABLE_TARGETS", s.kb_writable_targets, r"[·\-=]"),
                                  ("基线交付包项目", "BASELINE_PROJECTS", s.baseline_projects, "-")):
        ok = code in _codes(value, sep)
        items.append(Item(name, SUGGESTED, ok, [] if ok else [key]))
    hard = _hardcoded_gaps(code)
    items.append(Item("代码内写死的产品默认值", SUGGESTED, not hard, hard))
    return items


def summary(items: list[Item]) -> dict[str, Any]:
    """接口与页面用：x/y、必需项是否全过、缺项。"""
    return {"passed": sum(i.ok for i in items), "total": len(items),
            "required_ok": all(i.ok for i in items if i.level == REQUIRED),
            "missing": [{"name": i.name, "level": i.level, "missing": i.missing} for i in items if not i.ok]}
