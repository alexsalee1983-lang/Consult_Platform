"""六期 #1090 C10：立项页报价估算（只作对照，以合同为准；框架 v0.5 D3、示意 54-v4 新建项目“咨询档位”）。

估算 = 档位基准人日 × 规模系数；估算金额 = 估算人日 × 人日单价；与合同金额偏差超过阈值（默认 15%）提示项目经理。
- 输入全取合同要点卡（JSON 字段，无迁移）：consult_tier 咨询档位（标准 / 深度）、amount 合同金额、
  scale 规模（如“机构 3 家 · 系统 23 个 · 受访部门 6 个”）。
- 数值是试行 r1，代码里给默认值；产品配置 `quote:` 可逐项覆盖（专家复核后生效，见 products/README.md）。
- 纯程序计算，不调模型、不落库、不出正式报价；不记审计（只读）。
"""
from __future__ import annotations

import re
from typing import Any

CONSULT_TIERS = {"standard": "标准", "deep": "深度"}   # 轻量档不做（负责人 12-11 #1228 Q2，A193 清残留）
DEFAULTS: dict[str, Any] = {
    "rev": "r1",
    "base_days": {"standard": 70, "deep": 120},   # 档位基准人日（单机构、≤10 个系统、≤5 个受访部门）
    "day_rate": 0.5,          # 人日单价（万元 / 人日），产品配置覆盖
    "per_org": 0.1,           # 每多一家机构 +10%
    "per_system": 0.01,       # 系统超出 free_systems 的每个 +1%
    "free_systems": 10,
    "per_dept": 0.05,         # 受访部门超出 free_depts 的每个 +5%
    "free_depts": 5,
    "threshold": 0.15,        # 偏差超 15% 提示
}
_SCALE = {"orgs": r"(?:机构|单位|分行|子公司)\D{0,4}?(\d+)|(\d+)\s*(?:家|个机构)",
          "systems": r"系统\D{0,4}?(\d+)|(\d+)\s*(?:个|套)?系统",
          "depts": r"部门\D{0,4}?(\d+)|(\d+)\s*个?(?:受访)?部门"}


def params(override: dict | None = None) -> dict[str, Any]:
    p = {**DEFAULTS, "base_days": dict(DEFAULTS["base_days"])}
    for k, v in (override or {}).items():
        if k == "base_days" and isinstance(v, dict):
            p["base_days"].update({t: float(n) for t, n in v.items() if t in CONSULT_TIERS})
        elif k in DEFAULTS and k != "base_days":
            p[k] = v if k == "rev" else float(v)
    return p


def parse_tier(text: str) -> str | None:
    t = (text or "").strip()
    if t in CONSULT_TIERS:
        return t
    hits = [k for k, n in CONSULT_TIERS.items() if n in t]
    return hits[0] if len(hits) == 1 else None


def parse_amount(text: str) -> float | None:
    """合同金额 → 万元。认“120 万元”“1,200,000 元”“¥1200000”“1.2 亿”；读不出返回 None。"""
    t = (text or "").replace(",", "").replace("，", "").replace(" ", "")
    m = re.search(r"(\d+(?:\.\d+)?)(亿|万)?", t)
    if not m:
        return None
    n = float(m.group(1))
    unit = m.group(2) or ""
    value = n * 10000 if unit == "亿" else n if unit == "万" else n / 10000
    return value if value > 0 else None


def parse_scale(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for key, pat in _SCALE.items():
        m = re.search(pat, text or "")
        if m:
            out[key] = int(next(g for g in m.groups() if g))
    return out


def factor(scale: dict[str, int], p: dict[str, Any]) -> float:
    orgs, systems, depts = scale.get("orgs", 1), scale.get("systems", 0), scale.get("depts", 0)
    return (1 + p["per_org"] * max(0, orgs - 1) + p["per_system"] * max(0, systems - p["free_systems"])
            + p["per_dept"] * max(0, depts - p["free_depts"]))


def _value(fields: dict, key: str) -> str:
    v = fields.get(key)
    return str((v or {}).get("value", "") if isinstance(v, dict) else v or "")


def estimate(fields: dict, override: dict | None = None) -> dict[str, Any] | None:
    """按要点卡字段估算；没选咨询档位返回 None（立项页不出这一块）。"""
    tier = parse_tier(_value(fields, "consult_tier"))
    if tier is None:
        return None
    p = params(override)
    scale = parse_scale(_value(fields, "scale"))
    f = factor(scale, p)
    days = round(p["base_days"][tier] * f)
    amount = parse_amount(_value(fields, "amount"))
    est_amount = round(days * p["day_rate"], 1)
    deviation = round((est_amount - amount) / amount, 3) if amount else None
    alert = deviation is not None and abs(deviation) > p["threshold"]
    text = f"约 {days} 人日"
    if deviation is None:
        text += " · 合同金额未填或读不出，无法对照"
    else:
        text += f" · 与合同金额偏差 {'+' if deviation >= 0 else '−'}{abs(round(deviation * 100))}%"
        if alert:
            text += "（档位与合同不符，请核对）"
    return {"tier": tier, "tier_name": CONSULT_TIERS[tier], "scale": scale, "factor": round(f, 2),
            "base_days": p["base_days"][tier], "days": days, "day_rate": p["day_rate"], "est_amount": est_amount,
            "amount": amount, "deviation": deviation, "alert": alert, "threshold": p["threshold"],
            "rev": p["rev"], "text": text, "note": "只作对照，以合同为准；数值为试行版，专家复核后生效"}
