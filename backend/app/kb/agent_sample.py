"""依据原文 Agent 抽检（六期 #1173 分层抽检，负责人 2026-12-10 同意）。

- 适用：B10 程序切条、平台核验自动发布（auto_review=platform）且被抽中（sample_state=pending）的版本；
  #2308（负责人 2026-12-28“抽检按照你的建议来。写进规则”）起，依据层（SRC、REF、ENF）经知识审核 Agent 自动发布
  （auto_review=agent）的抽中版本也走这里，抽检模型须避开起草家族和知识审核 Agent 审过的家族（avoid_families），
  没有不同家族的模型即同家族降级、转人工；方法层、实践层等仍由知识专家人工抽检，不走这里。
- 开关 KB_SAMPLE_AGENT_SRC（默认关，测试 / 试用环境开）。开启后 kb-source-publish 每批抽中的版本排后台任务
  kb.sample_agent；积压用 python -m app.cli kb-sample-agent 排队。
- 知识审核 Agent（kb-reviewer，经 agents/call.py → gateway，role="review"，排除版本记录的起草家族）按 CHECKS
  核对条款号、截断、串条、与原件一致、机密级检测处理是否得当，判 passed / failed / 拿不准。
  拿不准、同家族降级（审核独立性不足）、模型出错或未接模型：不下结论，留在人工抽检队列。
  Agent 不授权任何工具，材料由平台从知识库读出放进消息（与 B11 知识审核同一做法）。
- 校准：Agent 下了结论的版本按 KB_SAMPLE_AGENT_CALIBRATE_RATE（默认 10%）抽中校准。#2332 方案 B（负责人
  2026-12-28“b”）：校准抽中的先按 Agent 结论生效，同时进知识专家事后复核队列（calib_due，并入“待抽检”待办）；
  复核不一致即以人工结论为准（Agent 判通过、专家判不通过的撤回生效，连带处理同人工抽检不通过），并计入一致率。
  最近 CALIB_WINDOW 次校准的一致率低于 KB_SAMPLE_AGENT_ACCURACY_MIN（满 CALIB_MIN 次才判）即自动退回全人工抽检。
  方案 B 之前按“暂不生效”挂在待抽检的校准记录用 kb-sample-agent --calib-release 一次性放行（只放 Agent 判通过的）。
  #2331：比例看全量结论（calib_stats / kb-sample-agent --calib-stats）；只看待抽检的会全是校准，属口径偏差。
- 结论计入抽检不通过率与自动暂停（autopublish.sample_stats 只看 sample_state，不分人和 Agent）。
- 审计 kb.sample（actor=agent:kb-reviewer）只记编号、版本、结论、模型、家族、是否校准，不记正文和理由。
"""
from __future__ import annotations

import json
import logging
import secrets
from datetime import datetime

from sqlalchemy import Row, and_, or_, select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.config import get_settings
from ..core.db import utcnow
from ..models import Job, KbItem, KbReview, KbVersion
from ..services import gateway, jobs
from . import agent_review, autopublish, candidate, meta, sources

log = logging.getLogger(__name__)

AGENT = "kb-reviewer"
REVIEWER = f"agent:{AGENT}"
ROLE = "sample_agent"
JOB = "kb.sample_agent"
ENQUEUE_BATCH = 50      # 每个任务的版本号个数（载荷远小于 jobs.MAX_PAYLOAD）；#2142 一批 50 次模型调用，在日常道限时内做得完
CALIB_WINDOW = 20
CALIB_MIN = 5
MAX_BODY = 6_000
MAX_NEIGHBOR = 1_500
CHECKS = {"clause_no": "条款号与标题、上下条衔接正确", "complete": "没有截断（句子、列项完整）",
          "single": "没有串条（不含上一条或下一条的内容）", "faithful": "与原件一致（没有错字、漏字、多出的文字）",
          "guard": "机密级检测处理得当（不含机密级内容，也没有把正常条文误当机密删掉）"}
VERDICTS = ("passed", "failed", "unsure")
# #2117 B86：上次没下结论只因模型不可用类（未登记、调用失败、格式解析不了、演示模式）的可重判，最多 RETRY 次；
# Agent 真拿不准、同家族降级、机密级仍留人工抽检
TEMP_NOTES = ("知识审核 Agent 未登记、已停用或 md 缺失", "模型调用失败", "Agent 返回格式无法解析", "未接入模型（演示模式）")
RETRY = 3

OUTPUT_RULES = """

---

# 平台调用说明（依据原文抽检）

本次不是条目审核，而是对**一条依据层条款**（程序从官方原件切分，或经知识审核 Agent 审核后自动发布）做抽检。按下面五项逐项核对，**只输出一个 JSON 对象**：

{"checks": {"clause_no": {"pass": true, "reason": "一句话"}, "complete": {...}, "single": {...},
            "faithful": {...}, "guard": {...}},
 "verdict": "passed | failed | unsure", "problem": "判 failed 时写明问题（至少 5 个字），否则留空"}

五项：clause_no 条款号与标题、上下条衔接正确；complete 没有截断；single 没有串条；faithful 与原件一致（对照
原件信息与上下条判断）；guard 机密级检测处理得当。五项都确定通过才写 passed；确定有问题写 failed；
材料不足以判断或拿不准一律写 unsure，不要猜。"""


def enabled(db: Session) -> tuple[bool, str]:
    """是否由 Agent 抽检；关闭时返回原因。"""
    if not get_settings().kb_sample_agent_src:
        return False, "KB_SAMPLE_AGENT_SRC=false"
    acc = accuracy(db)
    if acc["fallback"]:
        return False, f"校准一致率 {acc['rate']:.0%} 低于 {acc['min']:.0%}，退回全人工抽检"
    return True, ""


def accuracy(db: Session) -> dict:
    """最近 CALIB_WINDOW 次校准（Agent 下了结论、知识专家又人工抽检的）的一致率。"""
    agent_rows = db.execute(select(KbReview.version_id, KbReview.decision)
                            .where(KbReview.review_role == ROLE, KbReview.decision.in_(("approve", "reject")))
                            .order_by(KbReview.id.desc())).all()
    ids = [r.version_id for r in agent_rows]
    human = {vid: d for vid, d in db.execute(select(KbReview.version_id, KbReview.decision)
                                             .where(KbReview.review_role == "sample", KbReview.version_id.in_(ids)))
             } if ids else {}
    pairs = [(d, human[vid]) for vid, d in agent_rows if vid in human][:CALIB_WINDOW]
    agree = sum(a == h for a, h in pairs)
    floor = get_settings().kb_sample_agent_accuracy_min
    rate = agree / len(pairs) if pairs else 1.0
    return {"checked": len(pairs), "agree": agree, "rate": rate, "min": floor,
            "fallback": len(pairs) >= CALIB_MIN and rate < floor}


def agreement(db: Session, since: datetime, until: datetime) -> dict:
    """#2456（负责人 2027-01-01“按建议”选 B）专家一致率，按条、只出计数：
    basis 依据层家族 Agent 抽检（ROLE）与原审一致的比例——被抽版本都是原审判通过后自动发布的，抽检判通过即一致；
    拿不准（flag）不计分母、单列 unsure。manual 经验 / 方法层等非依据层的人工抽检（sample）另列，同一口径。
    依据层的人工 sample 是校准复核，算在 accuracy()，不进这里。rate 为百分数（一位小数），无样本为 None。"""
    basis_types = meta.KNOWLEDGE_LAYERS["依据"]
    rows = db.execute(select(KbReview.version_id, KbReview.review_role, KbReview.decision, KbItem.doc_type)
                      .join(KbVersion, KbVersion.id == KbReview.version_id).join(KbItem, KbItem.id == KbVersion.item_id)
                      .where(KbReview.review_role.in_((ROLE, "sample")), KbReview.created_at >= since,
                             KbReview.created_at < until).order_by(KbReview.id)).all()
    basis: dict[int, str] = {}
    manual: dict[int, str] = {}
    for vid, role, decision, doc_type in rows:       # 按条：同一版本取最后一次结论
        if role == ROLE and doc_type in basis_types:
            basis[vid] = decision
        elif role == "sample" and doc_type not in basis_types and decision in ("approve", "reject"):
            manual[vid] = decision

    def rate(ds: list[str]) -> dict:
        n = sum(d in ("approve", "reject") for d in ds)
        ok = sum(d == "approve" for d in ds)
        return {"checked": n, "agree": ok, "rate": round(ok * 100 / n, 1) if n else None}

    return {"basis": {**rate(list(basis.values())), "unsure": sum(d == "flag" for d in basis.values())},
            "manual": rate(list(manual.values()))}


def calibrate_draw() -> bool:
    """#2331：Agent 下了结论的按 KB_SAMPLE_AGENT_CALIBRATE_RATE（默认 10%）抽中校准。"""
    return secrets.SystemRandom().random() < get_settings().kb_sample_agent_calibrate_rate


def calib_stats(db: Session) -> dict:
    """#2331 只读：Agent 抽检结论的校准比例。全量口径（decided / calibrated）才是抽中比例；
    只看 sample_state=pending 的（pending_*）会只剩校准的——非校准结论已生效、离开 pending。
    waiting：校准抽中、版本仍 pending、知识专家还没人工抽检的（等人工）。"""
    rows = db.execute(select(KbReview.version_id, KbReview.findings, KbVersion.sample_state)
                      .join(KbVersion, KbVersion.id == KbReview.version_id)
                      .where(KbReview.review_role == ROLE, KbReview.decision.in_(("approve", "reject")))).all()
    calib = [r for r in rows if (r.findings or {}).get("calibration")]
    pend = [r for r in rows if r.sample_state == "pending"]
    ids = [r.version_id for r in calib if r.sample_state == "pending"]
    return {"rate": get_settings().kb_sample_agent_calibrate_rate, "decided": len(rows), "calibrated": len(calib),
            "pending_decided": len(pend), "pending_calibrated": len(ids), "waiting": len(calib_due_ids(db)),
            "releasable": len(_releasable(db))}


def _calib_rows(db: Session) -> list[Row]:
    """只取列（不建 ORM 实例，#1308 待办性能约束）：version_id、decision、findings。"""
    rows = db.execute(select(KbReview.version_id, KbReview.decision, KbReview.findings).where(KbReview.review_role == ROLE, KbReview.decision.in_(("approve", "reject"))))
    return [r for r in rows if (r.findings or {}).get("calibration")]


def calib_due_ids(db: Session) -> set[int]:
    """#2332 方案 B：校准抽中、知识专家还没事后复核（没有人工 sample 记录）的未下线版本号——等人工。"""
    ids = {r.version_id for r in _calib_rows(db)}
    if not ids:
        return set()
    done = set(db.scalars(select(KbReview.version_id).where(KbReview.review_role == "sample", KbReview.version_id.in_(ids))))
    live = set(db.scalars(select(KbVersion.id).join(KbItem, KbItem.id == KbVersion.item_id)
                          .where(KbVersion.id.in_(ids - done), KbItem.retired.is_(False))))
    return live


def calib_due(v: KbVersion) -> bool:
    """这个版本是否在等知识专家事后复核校准。"""
    rs = list(v.reviews)
    return (any(r.review_role == ROLE and r.decision in ("approve", "reject") and (r.findings or {}).get("calibration")
                for r in rs) and not any(r.review_role == "sample" for r in rs) and not v.item.retired)


def _releasable(db: Session) -> list[Row]:
    """方案 B 之前“暂不生效”挂在待抽检的校准记录里，Agent 判通过、还没人工复核、版本仍 pending 的。"""
    due = calib_due_ids(db)
    out = []
    for r in _calib_rows(db):
        if r.decision != "approve" or r.version_id not in due:
            continue
        v = db.get(KbVersion, r.version_id)
        if v.sample_state == "pending" and (v.auto_review == autopublish.PLATFORM or basis_agent(v)):
            out.append(r)
    return out


def release_calib(db: Session, actor: str, apply: bool = False) -> int:
    """#2332 方案 B 一次性放行：旧口径挂起的校准记录（Agent 判通过）按结论生效，仍留在事后复核队列。
    Agent 判不通过的不动（仍由知识专家人工抽检）；审计只记版本号与条数，不记原文。"""
    rows = _releasable(db)
    if apply:
        for r in rows:
            v = db.get(KbVersion, r.version_id)
            v.sample_state = "passed"
            db.commit()
            audit.record(db, actor=REVIEWER, action="kb.sample", result="allowed", doc_id=v.item.doc_id,
                         version=v.version, decision="pass", agent=AGENT, calibration=True, applied=True,
                         candidate=v.status == candidate.STATUS, calib_release=True)
            _consequences(db, v, "passed", "")
    audit.record(db, actor=actor, action="kb.sample_calib_release", result="allowed", count=len(rows), applied=apply,
                 version_ids=[r.version_id for r in rows][:200])
    return len(rows)


def temporary(r: KbReview) -> bool:
    """#2117：这条 Agent 抽检记录是不是模型不可用类没下结论（可重判）。"""
    return r.decision == "flag" and str((r.findings or {}).get("note") or "") in TEMP_NOTES


def basis_agent(v: KbVersion) -> bool:
    """#2308：依据层、知识审核 Agent 自动发布的版本。"""
    return v.auto_review == autopublish.AGENT and v.item.doc_type in meta.KNOWLEDGE_LAYERS["依据"]


def avoid_families(v: KbVersion) -> set[str]:
    """抽检模型要避开的家族：起草家族，以及知识审核 Agent（第一审、第二审）审过的家族。"""
    out = {agent_review.draft_family(v)}
    for r in v.reviews:
        if r.review_role != agent_review.ROLE:
            continue
        f = r.findings or {}
        out.add(str(f.get("model_family") or ""))
        d = f.get("dual")
        if isinstance(d, dict):
            out.update(str((d.get(k) or {}).get("family") or "") for k in ("first", "second"))
    out.discard("")
    return out


def eligible(v: KbVersion) -> bool:
    if v.auto_review != autopublish.PLATFORM and not basis_agent(v):
        return False
    if v.sample_state != "pending" or v.item.retired:
        return False
    mine = [r for r in v.reviews if r.review_role == ROLE]
    return all(temporary(r) and int((r.findings or {}).get("attempt") or 1) <= RETRY for r in mine)


def due(db: Session) -> list[KbVersion]:
    return [v for v in autopublish.sample_queue(db) if eligible(v)]


# #2468：待抽检（sample_state=pending）的去向，各去向之和 == 待抽检总数；只有 due 归 Agent 可跑
REASONS = {"due": "Agent 可抽检、待排队", "busy": "已在排队 / 执行中的 Agent 抽检任务里",
           "off_queue": "不是现行版本也不是候选（被新版取代、退回在审、已驳回），不进抽检队列",
           "retired": "条目已下线", "human_rule": "按规则人工抽检（人审版本被合规关 / 认可类抽中，来源为空）",
           "human_layer": "知识审核 Agent 发布的非依据层，按 #2308 人工抽检",
           "agent_unsure": "Agent 拿不准，转人工抽检", "same_family": "审核模型与起草模型同家族，转人工抽检",
           "guard": "条款含机密级内容，未发送给模型，转人工抽检", "calibration": "校准抽中，待知识专家复核",
           "retry_exhausted": "模型不可用类重判满次数，留人工（换真实模型后可 --retry-temp）",
           "other": "其他（已有 Agent 结论待回写等）"}


def reason(v: KbVersion, busy: set[int]) -> str:
    """#2468：一条待抽检版本为什么（不）被 Agent 选中；只返回去向键，不读正文。"""
    if v.item.retired:
        return "retired"
    if v.item.current_version_id != v.id and v.status != candidate.STATUS:
        return "off_queue"
    if eligible(v):
        return "busy" if v.id in busy else "due"
    if v.auto_review != autopublish.PLATFORM and not basis_agent(v):
        return "human_rule" if not v.auto_review else "human_layer"
    r = next((r for r in v.reviews if r.review_role == ROLE), None)
    f = (r.findings or {}) if r is not None else {}
    note = str(f.get("note") or "")
    if f.get("calibration"):
        return "calibration"
    if r is None:
        return "other"
    if temporary(r):
        return "retry_exhausted"
    if r.decision == "flag":
        return "same_family" if f.get("degraded") else "guard" if "机密级" in note else "agent_unsure"
    return "other"


def breakdown(db: Session) -> dict[str, int]:
    """#2468 只读：全部待抽检按去向计数（与 kb_rate_probe 的 sample_state=pending 总数同口径）。"""
    busy = active_ids(db)
    out: dict[str, int] = {}
    for v in db.scalars(select(KbVersion).where(KbVersion.sample_state == "pending")):
        k = reason(v, busy)
        out[k] = out.get(k, 0) + 1
    return out


def active_ids(db: Session) -> set[int]:
    """#2117：排队中、执行中的 kb.sample_agent 已带的版本号（每日补排不重复排）。
    #2468 防卡死：执行中但租期已过的（worker 挂了、没回收）不算占着，免得这些版本永远补排不上。"""
    out: set[int] = set()
    live = or_(Job.status == jobs.QUEUED,
               and_(Job.status == jobs.RUNNING, or_(Job.locked_until.is_(None), Job.locked_until >= utcnow())))
    for p in db.scalars(select(Job.payload).where(Job.kind == JOB, live)):
        try:
            out.update(int(x) for x in json.loads(p).get("version_ids") or [])
        except (ValueError, TypeError, AttributeError):
            continue
    return out


def enqueue(db: Session, created_by: str, ids: list[int] | None = None) -> int | None:
    """排一次批量抽检任务；开关关闭或没有待抽检的返回 None。"""
    if not enabled(db)[0]:
        return None
    if ids is None:
        reconcile(db)                 # #2117：每日补排先回写已有结论却仍待抽检的
        busy = active_ids(db)
        ids = [v.id for v in due(db) if v.id not in busy]
    if not ids:
        return None
    # #1694：全量待抽检超过任务载荷上限（jobs.MAX_PAYLOAD），按批排多个任务；返回第一个任务号
    first = None
    for i in range(0, len(ids), ENQUEUE_BATCH):
        jid = jobs.enqueue(db, JOB, {"version_ids": ids[i:i + ENQUEUE_BATCH]}, created_by=created_by, max_attempts=2)
        first = first or jid
    return first


def retry_temp(db: Session, actor: str, apply: bool = False) -> int:
    """#2319：模型不可用类没下结论（TEMP_NOTES，如 mock 期“返回格式无法解析”）的 Agent 抽检记录重判次数归零，
    换真实模型后可重新排队；只动 decision=flag 的临时记录，已下结论（approve / reject，含校准）的不碰。
    apply=False 只计数；审计只记条数。"""
    rows = [r for r in db.scalars(select(KbReview).join(KbVersion, KbVersion.id == KbReview.version_id)
                                  .where(KbReview.review_role == ROLE, KbReview.decision == "flag",
                                         KbVersion.sample_state == "pending")) if temporary(r)]
    if apply and rows:
        for r in rows:
            r.findings = {**(r.findings or {}), "attempt": 0}
        db.commit()
        audit.record(db, actor=actor, action="kb.sample_retry_temp", result="allowed", reset=len(rows))
    return len(rows)


def drop_temp(db: Session, actor: str, version_ids: list[int], apply: bool = False) -> int:
    """#2320：删掉指定版本上误落的 Agent 抽检临时记录（只删 TEMP_NOTES 类 flag，已下结论的不删）；审计记条数与版本号。"""
    if not version_ids:
        return 0
    rows = [r for r in db.scalars(select(KbReview).where(KbReview.review_role == ROLE,
                                                         KbReview.version_id.in_(version_ids))) if temporary(r)]
    if apply and rows:
        vids = sorted({r.version_id for r in rows})
        for r in rows:
            db.delete(r)
        db.commit()
        audit.record(db, actor=actor, action="kb.sample_drop_temp", result="allowed", dropped=len(rows), versions=vids)
    return len(rows)


def _neighbor(db: Session, v: KbVersion, step: int) -> str:
    """同一份原件切出的上一条 / 下一条（按导入顺序），供判断截断、串条和条号衔接。"""
    prefix = "-".join((v.item.import_key or "").split("-")[:2]) + "-"
    order = KbItem.id.desc() if step < 0 else KbItem.id
    cmp = KbItem.id < v.item_id if step < 0 else KbItem.id > v.item_id
    other = db.scalar(select(KbVersion).join(KbItem, KbItem.id == KbVersion.item_id)
                      .where(KbItem.import_key.like(prefix + "%"), cmp).order_by(order, KbVersion.id.desc()).limit(1))
    return "（无）" if other is None else f"{other.title}\n{other.body[:MAX_NEIGHBOR]}"


def _message(db: Session, v: KbVersion, web: dict | None = None) -> str:
    ref = ""
    if web and web.get("searched"):            # #2498 第 3 点：联网核对只作网络参考，不作依据（不改 agents/*.md）
        ref = "\n联网核对（网络参考，不作依据）：" + (
            f"官方原文网址 {web['url']}，与来源说明{'同一网站' if web.get('same_host') else '不是同一网站'}"
            if web.get("found") else "没有搜到官方原文网址")
    return (f"# 原件信息\n名称：{v.ref_document}　文号或标准号：{v.ref_code}　版本：{v.ref_version}　"
            f"现行状态：{v.ref_status}\n来源：{v.source_detail}\n平台核验：{'、'.join(sources.VERIFY_RULES.values())}"
            f"{ref}\n\n"
            f"# 待抽检条款\n标题：{v.title}\n\n{v.body[:MAX_BODY]}\n\n"
            f"# 上一条\n{_neighbor(db, v, -1)}\n\n# 下一条\n{_neighbor(db, v, 1)}")


def _clean(data: dict) -> tuple[str, dict, str]:
    raw = data.get("checks") if isinstance(data.get("checks"), dict) else {}
    checks = {}
    for k in CHECKS:
        c = raw.get(k) if isinstance(raw.get(k), dict) else {}
        checks[k] = {"pass": c.get("pass") is True, "reason": str(c.get("reason") or "没有给出")[:300]}
    verdict = str(data["verdict"]) if data.get("verdict") in VERDICTS else "unsure"
    problem = str(data.get("problem") or "").strip()[:1000]
    if verdict == "passed" and not all(c["pass"] for c in checks.values()):
        verdict = "unsure"                         # 结论与逐项不一致：不下结论
    if verdict == "failed" and len(problem) < 5:
        problem = "；".join(f"{CHECKS[k]}：{c['reason']}" for k, c in checks.items() if not c["pass"])[:1000]
        if len(problem) < 5:
            verdict = "unsure"
    return verdict, checks, problem


def judge(db: Session, v: KbVersion, web: dict | None = None) -> tuple[str, str, dict, str, str]:
    """知识审核 Agent 判一条（不写库）：返回 结论 passed / failed / unsure、说明、findings、模型、家族。
    check 与 #2347 已发布依据层缺陷率估计（defect_estimate）共用。"""
    model, family, note, findings = "", "", "", {}
    try:
        doc = call.load(db, AGENT)
        r = call.call(db, AGENT, _message(db, v, web), actor=AGENT, doc=doc, extra=OUTPUT_RULES, parse=call.json_object,
                      role="review", exclude_families=sorted(avoid := avoid_families(v)))
        out = r.completion
        model, family = out.model, agent_review.family(out.family, out.model)   # issue 2055：没记家族按模型 ID 认
        if out.demo:
            verdict, note = "unsure", "未接入模型（演示模式）"
        elif out.degraded or family in avoid:
            verdict, note = "unsure", "审核模型与起草模型同家族，独立性不足，转人工抽检"
            findings = {"model_family": family, "degraded": True, "family_issue": "same"}
        else:
            verdict, checks, problem = _clean(r.data)
            findings = {"checks": checks, "problem": problem, "model_family": out.family, "degraded": False}
            note = problem if verdict == "failed" else ("拿不准，转人工抽检" if verdict == "unsure" else "")
    except call.AgentUnavailable:
        verdict, note = "unsure", "知识审核 Agent 未登记、已停用或 md 缺失"
    except gateway.BlockedError:
        verdict, note = "unsure", "条款含机密级内容，未发送给模型"
    except gateway.RateLimited:                  # #2517：限流不记重判次数，交 run_batch 停下本批
        raise
    except gateway.GatewayError:
        verdict, note = "unsure", "模型调用失败"
    except call.OutputInvalid:
        verdict, note = "unsure", "Agent 返回格式无法解析"
    return verdict, note, findings, model, family


def check(db: Session, v: KbVersion) -> str:
    """抽检一条：返回 passed / failed（已生效）、calibration（已生效且进知识专家事后复核）、unsure / skipped（留人工）。"""
    if not eligible(v):
        return "skipped"
    on, why = enabled(db)
    if not on:
        return "skipped"
    from . import web_find

    web = web_find.cross_check(db, v, actor=REVIEWER)
    verdict, note, findings, model, family = judge(db, v, web)
    if web:
        findings = {**findings, "web_check": web}
    calib = verdict in ("passed", "failed") and calibrate_draw()
    decision = {"passed": "approve", "failed": "reject"}.get(verdict, "flag")
    head = {"passed": "Agent 抽检：通过", "failed": "Agent 抽检：不通过", "unsure": "Agent 抽检：拿不准，转人工抽检"}[verdict]
    if calib:
        head += "（校准抽中，已先生效，待知识专家事后复核）"
    prev = next((r for r in v.reviews if r.review_role == ROLE and r.reviewer == REVIEWER), None)
    findings = {**findings, "verdict": verdict, "calibration": calib, "note": note}
    if note in TEMP_NOTES and decision == "flag":     # #2117：模型不可用类记第几次，重判满 RETRY 次留人工
        findings["attempt"] = 1 + (int((prev.findings or {}).get("attempt") or 1) if prev is not None else 0)
    comment = (head + (f"；{note}" if note else ""))[:1000]
    if prev is None:
        v.reviews.append(KbReview(reviewer=REVIEWER, review_role=ROLE, decision=decision, comment=comment,
                                  findings=findings))
    else:                                            # kb_reviews 唯一约束：重判覆盖上一次没下结论的记录
        prev.decision, prev.comment, prev.findings, prev.created_at = decision, comment, findings, utcnow()
    applied = verdict in ("passed", "failed")          # #2332 方案 B：校准抽中也先生效
    shadow = v.status == candidate.STATUS
    if applied:
        v.sample_state = verdict
    db.commit()
    audit.record(db, actor=REVIEWER, action="kb.sample", result="allowed", doc_id=v.item.doc_id, version=v.version,
                 decision={"passed": "pass", "failed": "fail"}.get(verdict, "unsure"), agent=AGENT, model=model,
                 model_family=family, calibration=calib, applied=applied, candidate=shadow)
    if applied:
        _consequences(db, v, verdict, note)
    return "calibration" if calib else verdict


def _consequences(db: Session, v: KbVersion, verdict: str, note: str) -> None:
    """结论生效后的连带处理：计入暂停窗口；不通过的候选退回人工、现行版本撤回或登记质量事件。"""
    shadow = v.status == candidate.STATUS
    current = v.item.current_version_id == v.id and v.status == "published"
    autopublish.watch_pause(db, v.auto_review or autopublish.PLATFORM, REVIEWER)   # issue 1976：暂停出卡 / 达标恢复
    if verdict != "failed":
        return
    if shadow:                                   # 候选抽检不通过：不晋级，退回人工审核（同人工抽检）
        candidate.return_to_review(db, v, REVIEWER, "sample_failed")
    from . import ingest_run
    if current and ingest_run.is_ingest(v):      # #1222 入库流水线发布的：单条撤回，进例外清单
        ingest_run.withdraw(db, v, REVIEWER, ingest_run.WITHDRAWN)
    elif current:                                # 现行版本不通过：自动登记质量事件（同人工抽检）
        from ..services import quality_incidents
        quality_incidents.register_system(db, "kb.sample", category="fact_mismatch", ref_kind="kb_item",
                                          ref_id=v.item.doc_id, description=note)


def reconcile(db: Session, ids: list[int] | None = None) -> dict[str, int]:
    """#2117 B86：已有 Agent 抽检结论（approve / reject、非校准）却仍 sample_state=pending 的，按结论回写并连带处理。

    校准抽中的旧记录走 release_calib（#2332），这里不回写；开关关闭或校准一致率退回全人工时不回写。"""
    if not enabled(db)[0]:
        return {}
    q = select(KbReview).join(KbVersion, KbVersion.id == KbReview.version_id).where(
        KbReview.review_role == ROLE, KbReview.decision.in_(("approve", "reject")), KbVersion.sample_state == "pending",
        KbVersion.auto_review.in_((autopublish.PLATFORM, autopublish.AGENT)))
    if ids is not None:
        q = q.where(KbReview.version_id.in_(ids))
    counts: dict[str, int] = {}
    for r in list(db.scalars(q)):
        if (r.findings or {}).get("calibration"):
            continue
        v = db.get(KbVersion, r.version_id)
        if v.item.retired or not (v.auto_review == autopublish.PLATFORM or basis_agent(v)):   # #2127：已下线不回写
            continue
        verdict = "passed" if r.decision == "approve" else "failed"
        v.sample_state = verdict
        db.commit()
        audit.record(db, actor=REVIEWER, action="kb.sample", result="allowed", doc_id=v.item.doc_id, version=v.version,
                     decision={"passed": "pass", "failed": "fail"}[verdict], agent=AGENT, calibration=False,
                     applied=True, candidate=v.status == candidate.STATUS, reconcile=True)
        _consequences(db, v, verdict, str((r.findings or {}).get("note") or r.comment or "")[:1000])
        counts[verdict] = counts.get(verdict, 0) + 1
    return counts


def run_batch(db: Session, ids: list[int]) -> dict[str, int]:
    """#2468 防卡死：一条抛异常只回滚这一条（仍待抽检、下次补排再判），不拖垮整批；日志只记异常类名和版本号。
    #2517：撞模型限流（RateLimited）则整批停下，余下的不记重判次数，计 rate_limited。"""
    counts: dict[str, int] = {}
    for i, vid in enumerate(ids):
        try:
            v = db.get(KbVersion, vid)
            out = check(db, v) if v is not None else "skipped"
        except gateway.RateLimited:              # #2517：撞限流整批停下，余下的仍待抽检、下轮补排，不连打 429
            db.rollback()
            log.warning("Agent 抽检撞模型限流，本批余下 %s 条下轮再判", len(ids) - i)
            counts["rate_limited"] = counts.get("rate_limited", 0) + len(ids) - i
            break
        except Exception as e:  # noqa: BLE001  注入的 JobTimeout 继承 BaseException，照常上抛
            db.rollback()
            log.warning("Agent 抽检版本 %s 出错：%s", vid, type(e).__name__)
            out = "error"
        counts[out] = counts.get(out, 0) + 1
    return counts


@jobs.handler(JOB, with_db=True)
def _job(db: Session, payload: dict, ctx: jobs.JobContext) -> None:
    run_batch(db, [int(x) for x in payload.get("version_ids", [])])
