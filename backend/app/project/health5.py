"""六期 #1149 D13：我的项目一项目一卡——五灯小雷达、主要问题按“客户 / 我方 / 知识”分（总成 v2 第五节、54-v4 PCARD）。

不落库、不加表（Ponytail：利旧 A122 项目管理横线、A91 知识一行、A73 变更登记、事实卡）：
- 进度：主计划关口预测的最大顺延天数；没有排期为灰。
- 范围：待判定 + 待客户签认的变更单条数。
- 证据：未定的事实（待顾问确认 + 待客户补证）条数；还没有事实为灰。
- 客户：催收（资料 / 确认 / 签字）逾期条数，没有逾期但有待催收为黄。
- 投入：已生效 + 待定变更工期（天）占合同工期的比例（#2012 人日下线后改按工期，与变更登记册同口径）。
灯：ok 绿 / y 黄 / r 红 / g 灰（没有数据）。阈值读规则集（#1536：设置 › 规则与阈值 › 交付规则，改值走负责人审批卡），
卡上带当前规则集版本 rule_version；4 周真实数据复核上线后另做（决策记录 D12）。
主要问题每类最多两条，红在前；文字只取项目区已有的标题，不含客户原文以外的新内容。只给项目成员（非成员 404）。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from ..core import clock
from ..models import Project
from ..services import rule_set
from . import card_model, kb_writable, pm_line, requirements

AXES = ("进度", "范围", "证据", "客户", "投入")
SCORE = {"ok": 90, "y": 60, "r": 35, "g": 50}
ORDER = {"r": 0, "y": 1, "ok": 2, "g": 3}
LINK = {"进度": "plan", "范围": "change", "证据": "n3-report?part=facts", "客户": "plan", "投入": "plan"}


def thresholds() -> dict[str, tuple[int, int]]:
    """每个维度 (黄灯起点, 红灯起点)；进度按天、投入按百分比、其余按条数。不在每卡 sync（组合视图按项目数调用），
    多进程由 runtime_config.follow 追版本，本进程批准时 decide 即刷新。"""
    return rule_set.health_thresholds()


def _light(axis: str, v: float, th: dict[str, tuple[int, int]]) -> str:
    y, r = th[axis]
    return "r" if v >= r else "y" if v >= y else "ok"


def _top(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(items, key=lambda x: ORDER[x["light"]])[:2]


def card(db: Session, p: Project, today: date | None = None) -> dict[str, Any]:
    return card_plan(db, p, today)[0]


def card_plan(db: Session, p: Project, today: date | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """健康卡与它用的主计划（pm_line.plan）一起返回；#2017 组合视图据此出关口与本周客户会，免重算主计划。"""
    today = today or clock.today()
    ov = pm_line.overview(db, p, today)
    pl, co, ch = ov["plan"], ov["change_orders"], ov["chase"]
    req = requirements.summary(db, p, today, contract=False)
    facts = card_model.fact_cards(db, p)
    kb = kb_writable.project_line(db, p)

    open_ms = [m for m in pl["milestones"] if m["status"] != "done" and m["predicted"]]
    slip = max((m["slip_days"] for m in open_ms), default=0)
    scope = co["counts"]["candidate"] + co["counts"]["agreement"]
    mine = [f for f in facts if f["owner"] == "consultant"]
    theirs = [f for f in facts if f["owner"] == "client"]
    overdue = ch["counts"]["overdue"]
    days = int(req["duration_effective"]) + int(req["duration_pending"])
    base = requirements.contract_duration(db, p) if days else 0   # 没有工期变更不取合同工期（组合视图 N+1）
    pct = round(days / base * 100) if base else 0
    th, ver = thresholds(), rule_set.current_version()
    has_facts = bool(facts) or bool(card_model.fact_cards(db, p, "resolved"))

    raw = {
        "进度": ("g", "未排期") if not open_ms else (_light("进度", slip, th), f"顺延 {slip} 天" if slip else "按计划"),
        "范围": (_light("范围", scope, th), f"{co['counts']['candidate']} 条待判定、{co['counts']['agreement']} 条待签认"
                 if scope else "范围基线未变"),
        "证据": ("g", "还没有事实") if not has_facts else (_light("证据", len(facts), th), f"{len(facts)} 条事实未定"
                                                       if facts else "事实均已确定"),
        "客户": ((_light("客户", overdue, th), f"催收逾期 {overdue} 项") if overdue
                 else ("y" if ch["counts"]["total"] else "ok", f"待客户配合 {ch['counts']['total']} 项"
                       if ch["counts"]["total"] else "无待客户配合")),
        "投入": (_light("投入", abs(pct), th), (f"变更工期 {days:+d} 天" + (f"（合同 {base} 天，{pct:+d}%）" if base else "")) if days else "工期未变"),
    }
    lights = [{"axis": a, "light": raw[a][0], "score": SCORE[raw[a][0]], "why": raw[a][1], "link": LINK[a]} for a in AXES]

    client = [{"light": "r" if x["overdue"] else "y", "text": f"{x['kind']}：{x['what']}"
               + (f"，{x['due'][5:]} 到期" if x["due"] else "") + ("（已逾期）" if x["overdue"] else ""), "link": "plan"}
              for x in ch["items"]]
    if theirs:
        client.append({"light": "y", "text": f"{len(theirs)} 条事实待客户补证", "link": "n3-report?part=facts"})
    ours = [{"light": "y", "text": f"{len(mine)} 条事实待确认", "link": "n3-report?part=facts"}] if mine else []
    ours += [{"light": "r" if x["kind"] == "risk" else "y", "text": x["text"], "link": "plan"} for x in ov["issues"]["items"]]
    if co["counts"]["candidate"]:
        ours.append({"light": "y", "text": f"变更 {co['counts']['candidate']} 条待判定", "link": "change"})
    know = []
    if kb.get("defined") and kb.get("knowledge_blocked"):
        know.append({"light": "r", "text": f"知识 {kb['knowledge_blocked']} 章不能写", "link": "kb"})

    nxt = next((m for m in pl["milestones"] if m["status"] != "done"), None)
    meet = next((m for m in pl["milestones"] if m["status"] != "done" and pm_line.meeting_name(m["what"])
                 and m["predicted"] and m["predicted"] >= today.isoformat()), None)
    worst = min((x["light"] for x in lights), key=lambda c: ORDER[c])
    ms = pl["milestones"]
    progress = round(sum(m["status"] == "done" for m in ms) / len(ms) * 100) if ms else 0   # 单 1250：关口完成比例
    return {"code": p.code, "light": "ok" if worst == "g" else worst, "lights": lights, "thresholds_note": f"阈值按规则集 {ver}",
            "rule_version": ver,
            "issues": [{"group": "客户", "items": _top(client)}, {"group": "我方", "items": _top(ours)},
                       {"group": "知识", "items": _top(know)}],
            "phase": pl["phase"], "next_gate": ({"stage": nxt["stage"], "predicted": nxt["predicted"]} if nxt else None),
            "next_meeting": ({"name": pm_line.meeting_name(meet["what"]), "date": meet["predicted"],
                              "stage": meet["stage"], "page": pm_line.meeting_page(pm_line.meeting_name(meet["what"]), meet["stage"])}
                             if meet else None),
            "kb": kb, "progress": progress}, pl
