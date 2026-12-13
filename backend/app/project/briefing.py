"""D8 高层汇报从真源取要点（四期 A39，《交付链输入输出方案》第六节：程序从 D4 / D5 / D7 真源取要点，模型写结论与预判问答）。

- D4 真源是发现表（app/project/findings.py）：只取顾问确认过的发现（confirmed 及以后），草稿不算；
  先给按结论的计数，再按优先级、影响取不符合 / 部分符合 / 证据不足的前 MAX_FINDINGS 条，每条带 F 编号。
- D3 / D7 有 A34 结构化真源（structured.load）时从真源取：D3 给事实、判断、证据缺口计数与前几条缺口
  （敏感表态剔除记录只供内部，不进汇报）；D7 给按阶段的措施计数与按优先级排的前 MAX_MEASURES 条，带 M 编号和对应差距。
- D5（A36 前）及没有结构化真源的 D7：读交付件当前版本，每章取正文首句，标 [Dx §章节]。
- 五期 A80（审计第三节第 3、10 条）：D3 起草前给答案池要点块（answer_points：按控制项取已确认 / 自动确认的封闭题事实，
  带渠道、可信度来源和题号，严格保护不给）；D5 / D6 / D7 起草前给已确认发现摘要（findings_points，复用 _finding_lines）；
  D8 的 D5 要点有结构化真源时从真源取（_d5_lines），没有才读当前版本首句。
- 程序只摘不改写；模型据此写结论，引用编号让顾问能追溯。只读平台已有内容，不调模型、不记审计（调用方的运行步骤已审计）。
"""
from __future__ import annotations

import re

from pydantic import ValidationError
from sqlalchemy.orm import Session

from ..models import Finding, Project
from . import deliverables, findings, structured, survey

DELIVERABLE = "D8"
MARK = "# D8 汇报要点（平台从 D3 / D4 / D5 / D7 真源与当前版本摘取，结论以此为准）"
MAX_FINDINGS = 8
MAX_MEASURES = 8
MAX_GAPS = 3
SENTENCE_CHARS = 120
GAP_CONCLUSIONS = ("unmet", "partial", "insufficient")
LABELS = {"unmet": "不符合", "partial": "部分符合", "insufficient": "证据不足", "met": "符合", "na": "不适用"}
_RANK = {"高": 0, "中": 1, "低": 2}


def _confirmed(db: Session, project: Project) -> list[Finding]:
    return [f for f in findings.list_for_project(db, project) if f.status != "draft"]


def _finding_lines(rows: list[Finding]) -> list[str]:
    if not rows:
        return []
    counts = "、".join(f"{label} {n}" for c, label in LABELS.items()
                       if (n := sum(f.conclusion == c for f in rows)))
    gaps = sorted((f for f in rows if f.conclusion in GAP_CONCLUSIONS),
                  key=lambda f: (_RANK.get(f.priority, 3), _RANK.get(f.impact, 3), f.fid))
    out = ["## 发现表（D4 真源）", f"已确认发现 {len(rows)} 条：{counts}。"]
    for f in gaps[:MAX_FINDINGS]:
        parts = [f.domain, f.item, LABELS.get(f.conclusion, f.conclusion)]
        if f.priority:
            parts.append(f"优先级{f.priority}")
        if f.risk:
            parts.append(f"风险：{f.risk}")
        if f.recommendation:
            parts.append(f"建议：{f.recommendation}")
        out.append(f"- [{f.fid}] " + "｜".join(x for x in parts if x)[:300])
    if len(gaps) > MAX_FINDINGS:
        out.append(f"（另有 {len(gaps) - MAX_FINDINGS} 条差距见 D4 发现表）")
    return out


def _first_sentence(body: str) -> str:
    for line in body.splitlines():
        line = re.sub(r"^\s*(?:[-*+>]|\d+[.、)])\s*", "", line).strip()
        if not line or line.startswith(("#", "|")):
            continue
        m = re.match(r"(.+?[。！？；])", line)
        return (m.group(1) if m else line)[:SENTENCE_CHARS]
    return ""


def _doc_lines(db: Session, project: Project, code: str) -> list[str]:
    d = deliverables.get_deliverable(db, project, code)
    if d is None:
        return []
    out = []
    for s in d.sections:
        v = deliverables.get_version(s)
        if v is not None and (first := _first_sentence(v.body)):
            out.append(f"- [{code} §{s.title}] {first}")
    return [f"## {code} {d.title}", *out] if out else []


def _structured(db: Session, project: Project, code: str) -> structured.FactSheet | structured.Roadmap | None:
    data = structured.load(db, project.id, code)
    if data is None:
        return None
    try:
        return structured.SCHEMAS[code].model_validate(data)  # type: ignore[return-value]
    except ValidationError:                        # 旧格式真源：退回读当前版本
        return None


def _d3_lines(db: Session, project: Project) -> list[str]:
    m = _structured(db, project, "D3")
    if not isinstance(m, structured.FactSheet):
        return []
    facts = [f for f in m.facts if f.kind == "事实"]
    pending = sum(len(f.evidence) == 1 and f.confidence == "低" and not f.confirmed for f in facts)
    out = ["## D3 事实清单（结构化真源）",
           f"事实 {len(facts)} 条（待顾问确认 {pending} 条）、顾问判断 {len(m.facts) - len(facts)} 条、"
           f"证据缺口 {len(m.gaps)} 条。"]
    out += [f"- 证据缺口：{g.item}（需要 {g.need}）"[:300] for g in m.gaps[:MAX_GAPS]]
    return out


def _d7_lines(db: Session, project: Project) -> list[str]:
    m = _structured(db, project, "D7")
    if not isinstance(m, structured.Roadmap):
        return _doc_lines(db, project, "D7")
    phases = "、".join(f"{ph} {n}" for ph in structured.PHASES if (n := sum(x.phase == ph for x in m.measures)))
    high = sum(x.priority == "高" for x in m.measures)
    ms = sorted(m.measures, key=lambda x: (_RANK[x.priority], x.start_month, x.id))
    out = ["## D7 实施路线图（结构化真源）", f"措施 {len(ms)} 条：{phases}；高优先级 {high} 条。"]
    for x in ms[:MAX_MEASURES]:
        parts = [x.title, f"{x.phase} 第 {x.start_month}～{x.start_month + x.months - 1} 月", f"优先级{x.priority}",
                 x.owner, f"对应 {'、'.join(x.gaps)}" if x.gaps else ""]
        out.append(f"- [{x.id}] " + "｜".join(p for p in parts if p)[:300])
    if len(ms) > MAX_MEASURES:
        out.append(f"（另有 {len(ms) - MAX_MEASURES} 条措施见 D7 措施清单）")
    return out


def _d5_lines(db: Session, project: Project) -> list[str]:
    m = _structured(db, project, "D5")
    if not isinstance(m, structured.DesignPlan):
        return _doc_lines(db, project, "D5")
    head = f"目标运营模型 {len(m.model)} 部分；流程 {len(m.processes)} 个；告警分级 {len(m.alert_levels)} 级；指标 {len(m.metrics)} 项"
    if m.staffing:
        head += f"；人员测算合计 {sum(x.headcount for x in m.staffing)} 人"
    out = ["## D5 设计方案（结构化真源）", head + "。"]
    out += [f"- [D5 §{x.title}] {_first_sentence(x.text)}" for x in m.model if _first_sentence(x.text)]
    return out


def points(db: Session, project: Project) -> str:
    """D8 起草步骤的要点块；真源都还没有内容时返回空串（不加块，步骤照常按 inputs 读全文）。"""
    blocks = [_d3_lines(db, project), _finding_lines(_confirmed(db, project)), _d5_lines(db, project),
              _d7_lines(db, project)]
    blocks = [b for b in blocks if b]
    return "\n\n".join([MARK, *("\n".join(b) for b in blocks)]) if blocks else ""


# ---- 五期 A80：D3 答案池要点、D5 / D6 / D7 已确认发现摘要 ----

ANSWER_MARK = "# 调研答案池已确认事实（平台按控制项摘取；可写进 D3 事实清单，证据编号写题号）"
FINDINGS_MARK = "# 已确认发现摘要（平台从 D4 发现表真源摘取，优先级以此为准）"
FINDINGS_FOR = ("D5", "D6", "D7")
CHANNEL_NAMES = {"prefill": "资料预填", "self_assess": "客户自评包", "onsite": "现场题卡", "discussion": "开放讨论"}
SOURCE_NAMES = {"evidence": "现场证据", "document": "客户资料", "oral": "现场口述", "self": "客户自评",
                "extract": "资料抽取（待核对）"}
MAX_ANSWERS = 80


def answer_points(db: Session, project: Project) -> str:
    """D3 起草步骤的答案池要点块：每题取已确认（人工）或自动确认的那条封闭题答案，矛盾、待确认、待补证的不给。
    严格保护不给（客户事实只来自摘要卡，输出用占位符）。没有可用事实返回空串。"""
    if project.tier == "strict":
        return ""
    lines = []
    for row in survey.pool(db, project):
        if row["status"] not in ("confirmed", "auto"):
            continue
        a = next((x for x in row["answers"] if x.kind == "closed" and x.fact_status == row["status"]), None)
        if a is None:
            continue
        label = survey.option_label(db, a.qid, a.value) or a.value
        how = f"{a.confirmed_role}确认" if row["status"] == "confirmed" and a.confirmed_role else (
            "顾问确认" if row["status"] == "confirmed" else "平台自动确认")
        lines.append(f"- [{a.qid}] {a.control}：{label}（渠道：{CHANNEL_NAMES.get(a.channel, a.channel)}；"
                     f"来源：{SOURCE_NAMES.get(a.source, a.source)}；受访角色：{a.respondent_role}；{how}）"[:300])
    if not lines:
        return ""
    more = f"\n（另有 {len(lines) - MAX_ANSWERS} 条见答案池）" if len(lines) > MAX_ANSWERS else ""
    return "\n".join([ANSWER_MARK, *lines[:MAX_ANSWERS]]) + more


def findings_points(db: Session, project: Project, code: str) -> str:
    """D5 / D6 / D7 起草步骤的已确认发现摘要（顾问改过的优先级、改判的结论以发现表为准）；没有返回空串。"""
    if code not in FINDINGS_FOR:
        return ""
    lines = _finding_lines(_confirmed(db, project))
    return "\n".join([FINDINGS_MARK, *lines[1:]]) if lines else ""


def gap_list(db: Session, project: Project) -> list[dict[str, str]]:
    """D6 / D7 结构化写入前的差距清单：已确认、结论为不符合 / 部分符合 / 证据不足的发现（F 编号）。"""
    return [{"id": f.fid, "title": f.item[:200]} for f in _confirmed(db, project) if f.conclusion in GAP_CONCLUSIONS]
