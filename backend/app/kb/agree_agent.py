"""知识专家“同意 Agent 意见”批量审核（六期 #2227，总成 6.5 步 7、6.0 第 5 条）。

方法层、实践层由知识审核 Agent 初审，知识专家只看 Agent 标出项；Agent 已给明确结论的版本可以成批“同意”：
- 在审（in_review）：Agent 通过 = 按本人可审的角色（知识专家内容审核、知识管理员合规审核）通过；
  Agent 明确不通过（程序规则未过、阻断 / 重要问题、检查项没过、收录判定非“收录”）= 按 Agent 意见退回，理由取问题摘要。
- 待抽检（sample_state=pending）：Agent 通过 = 抽检通过；明确不通过 = 抽检不通过，理由同上。
- 逐条走 review.review / autopublish.sample_check：发布前检查、作者不能自审、单人发布规则与审计都和逐条一样。
- 跳过（写进 skipped，含原因，不中断其余）：Agent 还没出意见、没给结论、拿不准（检查项理由以“存疑”开头）、
  两家模型结论冲突或第二家没给结论（须裁决）、要人工定主条目、待抽检同时有使用反馈待复查，以及逐条规则拒绝的。
- 审计 kb.agree_agent 只记计数和版本编号，不记正文与意见。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import roles_of
from ..models import KbVersion, User
from . import agent_review as ar
from . import autopublish
from . import review as rv

LIMIT = 50


def _agent_record(v: KbVersion):
    return next((r for r in v.reviews if r.review_role == ar.ROLE and r.reviewer == ar.REVIEWER), None)


def _problems(f: dict) -> tuple[list[str], list[str]]:
    """返回 (明确问题, 拿不准的检查项)。专家输入（relaxed）下标为建议的检查项不算问题。"""
    hard = [f"程序规则未过：{ar.RULES.get(k, k)}" for k in f.get("rules_failed", [])]
    unsure: list[str] = []
    for k, c in f.get("checks", {}).items():
        if c.get("pass") or c.get("advisory"):
            continue
        reason = str(c.get("reason", ""))
        (unsure if reason.startswith("存疑") else hard).append(f"{ar.CHECKS.get(k, k)}：{reason}")
    hard += [f"{i['severity']}：{i.get('problem', '')}" for i in f.get("issues", [])
             if i.get("severity") in ("阻断", "重要")]
    verdict = f.get("verdict") or {}
    if verdict.get("verdict") not in (None, "", "include"):
        hard.append(f"收录判定：{verdict.get('label') or verdict['verdict']}（{'、'.join(verdict.get('reasons', [])[:4])}）")
    return hard, unsure


def opinion(v: KbVersion) -> tuple[str, str]:
    """Agent 意见归类：("pass", "") / ("fail", 退回理由) / ("skip", 跳过原因)。"""
    r = _agent_record(v)
    if r is None:
        return "skip", "知识审核 Agent 还没出意见"
    f = r.findings or {}
    if f.get("agent", "ok") != "ok":
        return "skip", f"知识审核 Agent 未给出结论（{f.get('note') or '没接模型或调用失败'}），请逐条审"
    dual = f.get("dual")
    if isinstance(dual, dict) and dual.get("conflict"):
        return "skip", "两家模型结论冲突，须裁决"
    if isinstance(dual, dict) and dual.get("second", {}).get("status") != "ok":
        return "skip", "第二家模型未给出结论，请逐条审"
    if f.get("precedence"):
        return "skip", "要人工定主条目（选优次序），请逐条审"
    hard, unsure = _problems(f)
    if unsure:
        return "skip", "Agent 拿不准：" + "；".join(unsure)[:180]
    if hard:
        return "fail", ("按知识审核 Agent 意见退回：" + "；".join(hard))[:1000]
    if r.decision == "approve" and ar.agent_passed(f):
        return "pass", ""
    return "skip", "Agent 没有给出明确意见，请逐条审"


def _role(db: Session, user: User, v: KbVersion) -> str | None:
    held = roles_of(db, user.id)
    done = {r.review_role for r in v.reviews if r.decision == "approve"}
    return next((role for role in rv.required_roles(v) if rv.ROLE_OF[role] in held and role not in done), None)


def _one(db: Session, user: User, v: KbVersion, comment: str) -> str | None:
    """处理一条，返回跳过原因（处理了返回 None）。"""
    kind, reason = opinion(v)
    if kind == "skip":
        return reason
    note = comment.strip()
    if v.status == "in_review":
        role = _role(db, user, v)
        if role is None:
            return "这个版本没有你能审的角色（已有人通过或角色不符）"
        if kind == "pass":
            rv.review(db, user, v, role, "approve", note or "同意知识审核 Agent 意见")
        else:
            rv.review(db, user, v, role, "reject", reason + (f"；{note}" if note else ""))
        return None
    if v.sample_state == "pending":
        if v.recheck_state == "pending":
            return "有使用反馈待复查，请逐条处理"
        if kind == "pass":
            autopublish.sample_check(db, user, v, "pass", note or "同意知识审核 Agent 意见")
        else:
            autopublish.sample_check(db, user, v, "fail", reason + (f"；{note}" if note else ""))
        return None
    return "不在待审或待抽检状态"


def batch(db: Session, user: User, version_ids: list[int], comment: str = "") -> dict:
    done: list[int] = []
    skipped: list[dict] = []
    for vid in dict.fromkeys(version_ids):
        v = db.get(KbVersion, vid)
        if v is None or v.item is None:
            skipped.append({"id": vid, "reason": "没有这个版本"})
            continue
        try:
            why = _one(db, user, v, comment)
        except rv.ReviewError as e:
            db.rollback()
            why = str(e)
        if why is None:
            done.append(vid)
        else:
            skipped.append({"id": vid, "reason": why[:200]})
    audit.record(db, actor=user.username, action="kb.agree_agent", result="allowed",
                 done=len(done), skipped=len(skipped), version_ids=done[:LIMIT])
    return {"done": done, "skipped": skipped}
