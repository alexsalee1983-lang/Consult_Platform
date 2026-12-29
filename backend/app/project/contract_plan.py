"""六期 A100：新建项目 ① 合同导入的下游产出（docs/项目交付整体框架.md v0.3 第二节 ①、第十节第 1～3 行；示意 36）。

在 A32 合同要点卡之上补三件，均按要点卡现算、不加表（Ponytail：规则仓库里没有，排周复用 forms.stage_weeks、
周期解析复用 stages.weeks_of，产品交付件取立项配置）：

1. 来源条款：抽取时按合同正文“第 n 条”切段，要点内容落在哪一条就标“合同第 n 条”（clause_source）；
   合同原文抽取后照旧删除（红线 4，删除约定），只留条号。
2. 交付件与验收标准逐条（deliverable_items）：要点卡“交付件清单”每行一项，验收标准按“交付件：标准”配对；
   按产品交付件标题与关键词对应平台交付件（D4、D5 + D7 …），对不上的标“项目管理任务”（如“培训 1 次”）。
   消费方：A119 验收对照。
3. 存疑项进“请您确认”A 类（kickoff_confirm）：交付件没写验收标准、范围类要点标“待与客户澄清”的。消费方：A102。
4. 初版主计划（master_plan）：按要点卡周期（没有用立项周数）与产品基线（交付件所属阶段、阶段相对工作量）排出
   各交付件起草日与完成周；改要点卡周期后随之变。消费方：A101 知识预检“哪天要用”、A102 启动包。

生产方未被消费前标“半成品”（MATURITY）。审计不记要点原文。
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy.orm import Session

from ..core import clock
from ..models import ContractCard, Project
from . import configs

MATURITY = "半成品"          # 消费方 A101、A102、A119 合并后改为正式
PM_TASK = "项目管理任务"
SCOPE_CONFIRM_KEYS = ("goal", "scope", "exclusions", "deliverables", "acceptance", "period", "milestones")
PRESALES_MARK = "=== 售前材料（选填，只用于背景与目标，不作合同约定）==="

_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CLAUSE = re.compile(r"(?m)^[ \t　#*]*第\s*([一二三四五六七八九十百零〇两\d]+)\s*条")
# 关键词 → 平台交付件代号（产品里没有的代号不用）；先对产品交付件标题，再对关键词
KEYWORDS: tuple[tuple[str, str], ...] = (
    ("启动", "D1"), ("调研", "D2"), ("事实清单", "D3"), ("现状", "D4"), ("差距", "D4"), ("评估报告", "D4"),
    ("设计方案", "D5"), ("目标方案", "D5"), ("制度", "D6"), ("路线图", "D7"), ("结项汇报", "D8"), ("汇报", "D8"),
)
_SPLIT = re.compile(r"\s*[：:｜|]\s*")


def cn_number(s: str) -> int | None:
    """“十二”“二十一”“3” → 整数；认不出返回 None。"""
    if s.isdigit():
        return int(s)
    total, cur = 0, 0
    for ch in s:
        if ch in _CN:
            cur = _CN[ch]
        elif ch == "十":
            total += (cur or 1) * 10
            cur = 0
        elif ch == "百":
            total += (cur or 1) * 100
            cur = 0
        else:
            return None
    return total + cur or None


def clauses(text: str) -> list[tuple[int, str]]:
    """合同正文按行首“第 n 条”切段：[(n, 该条正文)]；没有条号返回空。售前材料部分不算合同条款。"""
    text = text.split(PRESALES_MARK, 1)[0]
    ms = list(_CLAUSE.finditer(text))
    out = []
    for i, m in enumerate(ms):
        n = cn_number(m.group(1))
        if n is not None:
            out.append((n, text[m.start():ms[i + 1].start() if i + 1 < len(ms) else len(text)]))
    return out


def _norm(s: str) -> str:
    return re.sub(r"[\s，,。；;、：:（）()“”\"'·\-]", "", s)


def clause_of(value: str, cl: list[tuple[int, str]]) -> int | None:
    """要点内容出自哪一条：任一行（去标点后 ≥ 4 字）整行或前 8 字落在某条正文里，取第一处。"""
    if not cl or not value:
        return None
    bodies = [(n, _norm(b)) for n, b in cl]
    for line in value.splitlines():
        v = _norm(line.lstrip("-*•").strip())
        if len(v) < 4:
            continue
        for probe in (v, v[:8]):
            for n, b in bodies:
                if probe in b:
                    return n
    return None


def clause_source(base: str, value: str, cl: list[tuple[int, str]]) -> str:
    n = clause_of(value, cl)
    return f"{base}第 {n} 条" if n is not None else base


# ---- 交付件逐条 ----

def _lines(value: str) -> list[str]:
    return [x for x in (y.strip().lstrip("-*•").strip() for y in (value or "").splitlines()) if x]


def _product_deliverables(db: Session, p: Project) -> list[dict[str, Any]]:
    try:
        return list(configs.snapshot(db, p).get("deliverables") or [])
    except Exception:  # noqa: BLE001 配置坏了不对应，全部按项目管理任务提示
        return []


def map_codes(name: str, dl: list[dict[str, Any]]) -> list[str]:
    """合同交付件名称 → 平台交付件代号（可多个，如“设计方案及路线图”→ D5、D7）；对不上返回空。"""
    have = {d["code"]: str(d.get("title") or "") for d in dl}
    hits = [c for c, t in have.items() if t and t in name]
    hits += [c for k, c in KEYWORDS if k in name and c in have]
    out = list(dict.fromkeys(hits))
    return sorted(out, key=lambda c: int(c[1:]) if c[1:].isdigit() else 99)


def deliverable_items(db: Session, p: Project, card: ContractCard | None) -> list[dict[str, Any]]:
    """要点卡交付件清单逐条：名称、验收标准、对应平台交付件、是否项目管理任务、出处。"""
    if card is None:
        return []
    f = card.fields or {}
    dv, av = (f.get("deliverables") or {}), (f.get("acceptance") or {})
    acc: list[tuple[str, str]] = []
    for line in _lines(str(av.get("value") or "")):
        parts = _SPLIT.split(line, maxsplit=1)
        if len(parts) == 2 and parts[0] and parts[1]:
            acc.append((parts[0], parts[1]))
    dl = _product_deliverables(db, p)
    titles = {d["code"]: str(d.get("title") or d["code"]) for d in dl}
    out = []
    for line in _lines(str(dv.get("value") or "")):
        parts = re.split(r"\s*[｜|]\s*", line, maxsplit=1)      # 也认“交付件｜验收标准”一行写法
        name, crit = parts[0], (parts[1] if len(parts) == 2 else "")
        if not crit:
            key = _norm(name)
            crit = next((c for a, c in acc if _norm(a) and (_norm(a) in key or key in _norm(a))), "")
        codes = map_codes(name, dl)
        out.append({"name": name, "acceptance": crit, "codes": codes,
                    "titles": [f"{c} {titles.get(c, '')}".strip() for c in codes],
                    "pm_task": not codes, "mapped_to": " + ".join(codes) if codes else PM_TASK,
                    "source": str(dv.get("source") or "")})
    return out


def kickoff_confirm(db: Session, p: Project, card: ContractCard | None,
                    items: list[dict[str, Any]] | None = None) -> list[dict[str, str]]:
    """存疑项 → 启动会“请您确认”A 类（范围）建议确认项。"""
    if card is None:
        return []
    from .intake import FIELD_NAMES

    items = deliverable_items(db, p, card) if items is None else items
    out = [{"category": "A", "item": f"交付件“{x['name']}”的验收标准",
            "suggestion": "合同未写验收标准，建议启动会确认" + (f"（平台无对应，按{PM_TASK}跟踪）" if x["pm_task"] else ""),
            "source": x["source"]} for x in items if not x["acceptance"]]
    for k in SCOPE_CONFIRM_KEYS:
        v = (card.fields or {}).get(k) or {}
        if v.get("state") == "clarify":
            out.append({"category": "A", "item": FIELD_NAMES.get(k, k), "suggestion": "要点卡标“待与客户澄清”，建议启动会确认",
                        "source": str(v.get("source") or "")})
    done = {x["item"] for x in out}
    for k, choice in (card.decisions or {}).items():      # issue 1345：不一致项定为“交客户在启动会上确认”
        if choice == "client" and FIELD_NAMES.get(k, k) not in done:
            out.append({"category": "A", "item": FIELD_NAMES.get(k, k),
                        "suggestion": "合同与应答书、售前纪要不一致，项目经理定为交客户在启动会上确认", "source": "合同要点卡比对"})
    return out


# ---- 初版主计划 ----

def _period_weeks(period: str) -> int | None:
    from .stages import weeks_of

    n = weeks_of(period)
    if n is None:
        m = re.search(r"(\d+)\s*(?:个)?(?:自然)?周", period)
        n = int(m.group(1)) if m and 1 <= int(m.group(1)) <= 104 else None
    if n is None:
        m = re.search(r"(\d+)\s*个月", period)
        n = round(int(m.group(1)) * 52 / 12) if m and 1 <= int(m.group(1)) <= 24 else None
    return n


def master_plan(db: Session, p: Project, card: ContractCard | None) -> dict[str, Any]:
    """按要点卡周期与产品基线排初版主计划：每个平台交付件的阶段、周次、起草日、完成日。启动会（A103）后重排。"""
    from .forms import stage_weeks

    period_v = (card.fields or {}).get("period") or {} if card is not None else {}
    period = str(period_v.get("value") or "")
    weeks = _period_weeks(period) if period else None
    source = str(period_v.get("source") or "合同要点卡") if weeks else "立项周数"
    weeks = weeks or p.total_weeks or 12
    ds = re.findall(r"\d{4}-\d{2}-\d{2}", period)
    try:
        start = date.fromisoformat(ds[0]) if ds else None
    except ValueError:
        start = None
    start_source = "合同周期起始日" if start else "立项日（启动会确认开工日后重排）"
    start = start or (p.created_at.date() if p.created_at else clock.today())
    dl = _product_deliverables(db, p)
    prod = SimpleNamespace(deliverables=[SimpleNamespace(stage=str(d.get("stage") or "")) for d in dl])
    when = stage_weeks(prod, weeks)
    rows = []
    for d in dl:
        w = when.get(str(d.get("stage") or ""))
        if not w:
            continue
        nums = [int(x) for x in re.findall(r"\d+", w)]
        first, last = nums[0], nums[-1]
        rows.append({"code": d["code"], "title": str(d.get("title") or ""), "stage": d.get("stage"), "weeks": w,
                     "draft_on": (start + timedelta(weeks=first - 1)).isoformat(),
                     "due_on": (start + timedelta(weeks=last) - timedelta(days=1)).isoformat()})
    return {"label": "初版主计划（启动会后重排）", "maturity": MATURITY, "weeks": weeks, "weeks_source": source,
            "start": start.isoformat(), "start_source": start_source, "rows": rows}


def outputs(db: Session, p: Project, card: ContractCard | None) -> dict[str, Any]:
    """要点卡页用的三件产出（逐条交付件、A 类存疑、初版主计划）。"""
    items = deliverable_items(db, p, card)
    return {"items": items, "kickoff_confirm": kickoff_confirm(db, p, card, items), "plan": master_plan(db, p, card)}
