"""六期 A118：⑱ D8 结项汇报（`docs/项目交付整体框架.md` v0.3 ⑱、联动第 25 条；示意 36）。无新表、不迁移。

- 汇报对象、时长、回避话题由人填（只有人知道）；汇报对象候选取 ④ 启动会回流（A103）已确认会议的 C 类
  （高层汇报对象、决策机制、客户项目负责人），人可改。回避话题不落库、不写进 D8，只用来过滤。
- 结论先行；要点只取客户确认版：D4 已签署才取发现表要点（briefing._finding_lines，只取顾问确认过的发现），
  方案 D5 / D7 已签署（⑰ 方案评审后定稿签字）才取真源要点；没签署的列在 missing，不进汇报。
- 时长定页数：每 PAGE_MINUTES 分钟一页（MIN_PAGES～MAX_PAGES），要点按页数截取（每页 LINES_PER_PAGE 行）。
- 报告与客户沟通 Agent（report-writer）经 agents/call.py 写一句话结论与预判问答（模型只经网关）；没接模型时结论由程序
  按计数拼、问答留空。要点、结论、问答里含回避话题的整行剔除，只报剔除条数。
- 写入 D8：按固定四章（结论 / 差距分析要点 / 方案与路线图要点 / 备用页：预判问答）建大纲并逐章写新版本
  （deliverables.write_section：机密级检测、签署后拒写照旧）；D8 已有别的大纲且有正文时 409，不覆盖。
  导出 PPT 走现有导出约定 `GET /api/projects/{code}/deliverables/D8/export?format=pptx`（汇报对象与时长写在讲稿备注）。
- 资质边界：只写差距分析、符合性初判、整改建议。严格保护不在平台起草（422）。
审计只记页数、条数、剔除数、长度，不记汇报对象、回避话题、要点和问答原文。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..models import Meeting, MeetingItem, Project, User
from ..services import gateway, guard
from . import briefing, deliverables

AGENT = "report-writer"
DELIVERABLE = "D8"
AUDIENCE_KEYS = ("exec_audience", "decision", "client_lead")
SOURCES = {"D4": "差距分析报告", "D5": "设计方案", "D7": "实施路线图"}
CHAPTERS = ("结论", "差距分析要点", "方案与路线图要点", "备用页：预判问答")
PAGE_MINUTES = 3
MIN_PAGES, MAX_PAGES = 3, 15
LINES_PER_PAGE = 5
MAX_QA = 8
MAX_TEXT = 300
DEFAULT_MINUTES = 30


class ClosingError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def pages_for(minutes: int) -> int:
    return max(MIN_PAGES, min(MAX_PAGES, int(minutes) // PAGE_MINUTES))


def audience_candidates(db: Session, project: Project) -> list[dict]:
    """最近一次已确认的启动会回流里 C 类汇报相关项（确认值或改后值）；没有确认的启动会返回空。"""
    m = db.scalar(select(Meeting).where(Meeting.project_id == project.id, Meeting.kind == "kickoff",
                                        Meeting.status == "confirmed").order_by(Meeting.id.desc()))
    if m is None:
        return []
    rows = db.scalars(select(MeetingItem).where(MeetingItem.meeting_id == m.id, MeetingItem.category == "C",
                                                MeetingItem.key.in_(AUDIENCE_KEYS))).all()
    out = []
    for i in sorted(rows, key=lambda r: AUDIENCE_KEYS.index(r.key)):
        value = (i.value if i.result == "change" else i.suggested).strip()
        if value and i.result != "pending":
            out.append({"key": i.key, "label": i.label, "value": value, "source": "启动会回流"})
    return out


def _signed(db: Session, project: Project, code: str) -> bool:
    d = deliverables.get_deliverable(db, project, code)
    return d is not None and d.status == "signed"


def sources(db: Session, project: Project) -> tuple[list[str], list[str], list[dict]]:
    """(差距分析要点, 方案要点, 未取的来源)。只取已签署（客户确认版 / 定稿）的 D4、D5、D7。"""
    missing: list[dict] = []
    gap: list[str] = []
    plan: list[str] = []
    if _signed(db, project, "D4"):
        gap = briefing._finding_lines(briefing._confirmed(db, project))[1:]
    else:
        missing.append({"code": "D4", "reason": "D4 还没有客户确认版（中期汇报回流后签署）"})
    for code, fn in (("D5", briefing._d5_lines), ("D7", briefing._d7_lines)):
        if _signed(db, project, code):
            plan += fn(db, project)[1:]
        else:
            missing.append({"code": code, "reason": f"{code} {SOURCES[code]}还没有定稿签字（方案评审回流后签署）"})
    return gap, plan, missing


def _norm(topics: list[str]) -> list[str]:
    return [t for t in dict.fromkeys(" ".join(str(x).split())[:40] for x in topics or []) if t]


def _hits(text: str, topics: list[str]) -> bool:
    low = text.lower()
    return any(t.lower() in low for t in topics)


def _filter(lines: list[str], topics: list[str]) -> tuple[list[str], int]:
    kept = [x for x in lines if not _hits(x, topics)]
    return kept, len(lines) - len(kept)


def _trim(gap: list[str], plan: list[str], topics: list[str], minutes: int) -> tuple[list[str], list[str], int]:
    """剔除含回避话题的行，再按时长定的页数截取（差距分析要点占一半）。"""
    budget = (pages_for(minutes) - 1) * LINES_PER_PAGE
    gap, a = _filter(gap, topics)
    plan, b = _filter(plan, topics)
    gap = gap[:budget // 2]
    return gap, plan[:budget - len(gap)], a + b


def _check(db: Session, user: User, project: Project, text: str, action: str) -> None:
    r = guard.check(text)
    if r.blocked:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     reason="guard", categories=sorted({f.kind for f in r.findings}))
        db.commit()
        raise ClosingError(422, f"{r.summary()}，没有生成")


def _program_conclusion(gap: list[str], plan: list[str]) -> str:
    parts = [x for x in (gap[:1] + plan[:1]) if x and not x.startswith("-")]
    return "本次差距分析与整改建议要点：" + "；".join(parts) if parts else ""


TASK = """

---

## 本次任务：D8 结项汇报的结论与预判问答

下面给你结项汇报的汇报对象、时长和平台从客户确认版 D4、定稿方案摘取的要点（要点以此为准，不另找）。
- conclusion：结论先行，一到三句话，说清差距分析的总体判断和最该先做的整改建议，引用要点里的编号（如 [F-01]、[M-01]）。
- qa：站在汇报对象的角度预判最可能被问到的问题，每条 {"q": 问题, "a": 一到两句回答，引用编号}，最多 8 条。
- “回避话题”里列的内容一律不要出现，不提、不暗示。
只输出一个 JSON 对象 {"conclusion": "...", "qa": [...]}；只写差距分析、符合性初判、整改建议，不出具或暗示测评、认证结论；
不写口令、密钥、IP、个人联系方式，人员只写岗位。
"""


def _message(audience: str, minutes: int, topics: list[str], gap: list[str], plan: list[str]) -> str:
    avoid = "、".join(topics) or "无"
    return (f"汇报对象：{audience or '（未填）'}\n时长：{minutes} 分钟\n回避话题：{avoid}\n\n"
            "## 差距分析要点（客户确认版 D4）\n" + ("\n".join(gap) or "（无）") +
            "\n\n## 方案与路线图要点（定稿）\n" + ("\n".join(plan) or "（无）"))


def _qa(raw: object) -> list[dict]:
    out = []
    for x in raw if isinstance(raw, list) else []:
        if isinstance(x, dict) and (q := " ".join(str(x.get("q") or "").split())[:MAX_TEXT]):
            out.append({"q": q, "a": " ".join(str(x.get("a") or "").split())[:MAX_TEXT]})
    return out[:MAX_QA]


def view(db: Session, project: Project) -> dict:
    """页面初始：汇报对象候选、可取来源、默认时长与页数。"""
    gap, plan, missing = sources(db, project)
    return {"audience_candidates": audience_candidates(db, project), "missing": missing,
            "counts": {"gap": len(gap), "plan": len(plan)}, "minutes": DEFAULT_MINUTES,
            "pages": pages_for(DEFAULT_MINUTES), "export": f"/api/projects/{project.code}/deliverables/D8/export?format=pptx"}


def draft(db: Session, user: User, project: Project, audience: str, minutes: int, avoid: list[str]) -> dict:
    action = "closing_report.draft"
    if project.tier == "strict":
        raise ClosingError(422, "严格保护项目的结项汇报在客户现场完成，平台不起草")
    topics = _norm(avoid)
    audience = " ".join(audience.split())
    _check(db, user, project, "\n".join([audience, *topics]), action)
    gap, plan, missing = sources(db, project)
    if not gap and not plan:
        raise ClosingError(409, "还没有客户确认版要点：D4 签署或方案定稿签字后再起草结项汇报")
    gap, plan, cut = _trim(gap, plan, topics, minutes)
    try:
        res = call.call(db, AGENT, _message(audience, minutes, topics, gap, plan), actor=user.username, extra=TASK,
                        project=project, parse=call.json_object)
    except (gateway.GatewayError, call.OutputInvalid, call.AgentUnavailable) as e:
        audit.record(db, actor=user.username, action=action, result="error", project_code=project.code,
                     reason=type(e).__name__)
        db.commit()
        raise ClosingError(502, f"预判问答生成失败（{type(e).__name__}），可稍后重试") from e
    data = res.data if isinstance(res.data, dict) else {}
    conclusion = " ".join(str(data.get("conclusion") or "").split())[:MAX_TEXT] or _program_conclusion(gap, plan)
    qa = _qa(data.get("qa"))
    cut_other = 0
    if _hits(conclusion, topics):
        conclusion, cut_other = _program_conclusion(gap, plan), 1
        if _hits(conclusion, topics):
            conclusion = ""
    kept = [x for x in qa if not _hits(f"{x['q']} {x['a']}", topics)]
    cut_other += len(qa) - len(kept)
    removed = cut + cut_other
    out = {"audience": audience, "minutes": minutes, "pages": pages_for(minutes), "conclusion": conclusion,
           "gap": gap, "plan": plan, "qa": kept, "removed": removed, "missing": missing,
           "demo": bool(res.completion.demo)}
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 pages=out["pages"], gap=len(gap), plan=len(plan), qa=len(kept), removed=removed,
                 avoid=len(topics), demo=out["demo"])
    db.commit()
    return out


def bodies(audience: str, minutes: int, conclusion: str, gap: list[str], plan: list[str], qa: list[dict]) -> list[str]:
    note = f"**讲稿**：汇报对象 {audience or '（未填）'}；时长 {minutes} 分钟；结论先行，要点只取客户确认版。"
    qa_lines = [f"- 问：{x['q']}\n  答：{x['a']}" for x in qa] or ["- （未生成预判问答）"]
    return [f"{conclusion or '（结论待填）'}\n\n{note}", "\n".join(gap) or "（无客户确认版 D4 要点）",
            "\n".join(plan) or "（无定稿方案要点）", "\n".join(qa_lines)]


def write(db: Session, user: User, project: Project, audience: str, minutes: int, avoid: list[str],
          conclusion: str, qa: list[dict]) -> dict:
    """写入 D8：要点由服务端重新取（不信客户端），结论与问答由人核过后提交；含回避话题的行再剔一次。"""
    action = "closing_report.write"
    if project.tier == "strict":
        raise ClosingError(422, "严格保护项目的结项汇报在客户现场完成，平台不起草")
    topics = _norm(avoid)
    gap, plan, _ = sources(db, project)
    if not gap and not plan:
        raise ClosingError(409, "还没有客户确认版要点：D4 签署或方案定稿签字后再写入 D8")
    gap, plan, cut = _trim(gap, plan, topics, minutes)
    conclusion = " ".join(conclusion.split())[:MAX_TEXT]
    if _hits(conclusion, topics):
        raise ClosingError(422, "结论里含回避话题，请改写后再写入")
    qa = _qa(qa)
    kept = [x for x in qa if not _hits(f"{x['q']} {x['a']}", topics)]
    d = deliverables.require_deliverable(db, project, DELIVERABLE)
    titles = [s.title for s in sorted(d.sections, key=lambda s: s.seq)]
    if titles != list(CHAPTERS):
        if any(s.current_version for s in d.sections):
            raise ClosingError(409, "D8 已有别的大纲和正文，不覆盖；请在交付件页对照修改")
        deliverables.set_outline(db, user, project, d, list(CHAPTERS), agent_code=AGENT)
    written = 0
    for seq, body in enumerate(bodies(" ".join(audience.split()), minutes, conclusion, gap, plan, kept), 1):
        s = deliverables.require_section(d, seq)
        v = deliverables.get_version(s)
        if v is not None and v.body.strip() == body.strip():
            continue
        deliverables.write_section(db, user, project, d, seq, body, note="A118 结项汇报写入",
                                   base_version=s.current_version)
        written += 1
    removed = cut + len(qa) - len(kept)
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 deliverable=DELIVERABLE, sections=written, qa=len(kept), removed=removed, length=len(conclusion))
    db.commit()
    return {"written": written, "removed": removed,
            "export": f"/api/projects/{project.code}/deliverables/{DELIVERABLE}/export?format=pptx"}
