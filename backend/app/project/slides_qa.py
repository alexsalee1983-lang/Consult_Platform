"""六期 #1231（54-v4 m1 / n3-slides / n4-slides “预判问答”页签）：启动会、中期汇报、方案评审材料的预判问答草稿。无新表、不迁移。

- 预判问答单源（#1489，Agent 规划审视建议 7）：问题来自质量评审（签级）出的挑战清单，报告与客户沟通 Agent 据此执笔，
  一条挑战一条问答，不另出一套；启动会取 D1、中期汇报取 D4、方案评审取 D5 / D7 最近一次已完成评审的挑战清单，
  没有就 409（先评审）。下面的要点是作答素材：
- 启动会：从“请您确认”A～G 的建议值与来源取要点（kickoff_pack.confirm_list），待补的也列出，提醒会上请客户定；
- 中期汇报：从顾问确认过的发现取要点（briefing._finding_lines，报告此时还没客户确认，草稿发现不取）；
  方案评审：从目标方案 D5、实施路线图 D7 的真源要点取（briefing._d5_lines / _d7_lines）。
- 报告与客户沟通 Agent（report-writer）经 agents/call.py 起草问答（模型只经网关），不落库：问答是汇报人的会前准备，
  人改后自用，不进客户材料。结项汇报的问答随 D8 写入，走 closing_report（A118）。
- 没接模型（演示）问答留空；严格保护不在平台起草（422）；资质边界只写差距分析、符合性初判、整改建议。
审计只记阶段、挑战条数、要点条数、问答条数，不记挑战、要点和问答原文。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.errors import ServiceError
from ..models import Deliverable, Project, User
from ..services import gateway
from . import briefing, kickoff_pack, quality
from .closing_report import _qa

AGENT = "report-writer"
STAGES = {"kickoff": "启动会", "midterm": "中期汇报", "review": "方案评审"}
SOURCES = {"kickoff": "“请您确认”清单的建议值与来源", "midterm": "差距分析（顾问已确认的发现）", "review": "目标方案与实施路线图"}
CHALLENGE_FROM = {"kickoff": ("D1",), "midterm": ("D4",), "review": ("D5", "D7")}   # 挑战清单取自哪份交付件的评审
MAX_POINTS = 20


class SlidesQaError(ServiceError):
    pass


def _kickoff_lines(db: Session, project: Project) -> list[str]:
    return [f"- [{i['category']} {i['category_name']} · {i['label']}] 建议：{i['suggested'] or '待补（会上请客户定）'}"
            f"（来源：{i['source']}）" for i in kickoff_pack.confirm_list(db, project)]


def points(db: Session, project: Project, stage: str) -> list[str]:
    if stage == "kickoff":
        return _kickoff_lines(db, project)[:MAX_POINTS * 2]
    if stage == "midterm":
        return briefing._finding_lines(briefing._confirmed(db, project))[1:MAX_POINTS + 1]
    return (briefing._d5_lines(db, project)[1:] + briefing._d7_lines(db, project)[1:])[:MAX_POINTS]


def challenge_list(db: Session, project: Project, stage: str) -> list[dict]:
    """本阶段材料对应交付件最近一次已完成质量评审的挑战清单（签级评审才出）。"""
    out: list[dict] = []
    for code in CHALLENGE_FROM.get(stage, ()):
        d = db.scalar(select(Deliverable).where(Deliverable.project_id == project.id, Deliverable.code == code))
        r = quality.latest_done_review(db, d) if d is not None else None
        out += quality.challenges(r.report) if r is not None else []
    return out[:quality.MAX_CHALLENGES]


def _task(stage: str, name: str) -> str:
    return f"""

---

## 本次任务：{name}材料的预判问答

上面先是质量评审给出的挑战清单，再是平台从{SOURCES[stage]}摘取的要点（以此为准，不另找）。
以挑战清单为题，按顺序一条挑战写一条问答，不另加问题：每条 {{"q": 问题, "a": 一到两句建议口径，引用要点里的编号}}。
口径敏感处（是否能拿去给监管看、是不是测评结论、投入与人日）要给稳妥答法；涉及范围外的要求只答“登记变更后书面答复”，会上不承诺。
只输出一个 JSON 对象 {{"qa": [...]}}；只写差距分析、符合性初判、整改建议，不出具或暗示测评、认证结论；
不写口令、密钥、IP、个人联系方式，人员只写岗位。
"""


def _challenge_block(asks: list[dict]) -> str:
    return "## 质量评审挑战清单\n" + "\n".join(
        f"{i}. [{a['role']}] {a['question']}（当前稿件能否应对：{a['coverage']}；建议补充：{a['supplement']}）"
        for i, a in enumerate(asks, 1))


def draft(db: Session, user: User, project: Project, stage: str) -> dict:
    name = STAGES.get(stage)
    if name is None:
        raise SlidesQaError(422, "只支持启动会、中期汇报、方案评审；结项汇报的问答在结项汇报材料里起草")
    if project.tier == "strict":
        raise SlidesQaError(422, "严格保护项目的汇报材料在客户现场完成，平台不起草")
    lines = points(db, project, stage)
    if not lines:
        need = {"kickoff": "“请您确认”清单还没有内容", "midterm": "差距分析里还没有确认过的发现"}.get(stage, "目标方案、路线图还没有内容")
        raise SlidesQaError(409, f"{need}，先完成再起草预判问答")
    asks = challenge_list(db, project, stage)
    if not asks:
        src = "、".join(CHALLENGE_FROM[stage])
        raise SlidesQaError(409, f"{src} 还没有带挑战清单的质量评审（签级评审出挑战清单），先评审再起草预判问答")
    try:
        res = call.call(db, AGENT, f"{_challenge_block(asks)}\n\n## {name}要点\n" + "\n".join(lines),
                        actor=user.username, extra=_task(stage, name), project=project, parse=call.json_object)
    except (gateway.GatewayError, call.OutputInvalid, call.AgentUnavailable) as e:
        audit.record(db, actor=user.username, action="slides_qa.draft", result="error", project_code=project.code,
                     stage=stage, reason=type(e).__name__)
        db.commit()
        raise SlidesQaError(502, f"预判问答生成失败（{type(e).__name__}），可稍后重试") from e
    data = res.data if isinstance(res.data, dict) else {}
    qa = _qa(data.get("qa"))[:len(asks)]                 # 一条挑战一条问答，只出一份
    demo = bool(res.completion.demo)
    audit.record(db, actor=user.username, action="slides_qa.draft", result="allowed", project_code=project.code,
                 stage=stage, challenges=len(asks), points=len(lines), qa=len(qa), demo=demo)
    db.commit()
    return {"stage": stage, "challenges": len(asks), "points": len(lines), "qa": qa, "demo": demo}
