"""六期 A109：⑧ 现场访谈与观察（docs/项目交付整体框架.md v0.3 ⑧、联动第 12、16、17 条）。无新表、无迁移。

- 今日日程：A106 日程（interview_plan.schedule_for）按日期筛出当天各场，已结束的场（当天该角色已有访谈纪要 I-xx）标 done。
- 本场（view）：取 A106 该角色的提纲卡（新增角色按相近模板派生），主问题逐题给快捷点选（符合 / 部分 / 不符合 / 不清楚 / 要证据）；
  每题带现场提示（答案池里与自评 / 资料冲突、自评答了什么、已在催补证）和追问建议（按点选预先算好，断网也能看）；
  观察点由评估项生成（提纲卡“现场要看”与关键控制项），结束时每条观察记现场观察证据编号 O-xx。
  追问建议是程序规则（点选 × 提示 × 同控制项追问题），不调模型。
- 实时打码（mask）：顾问边记边过机密级检测，命中处换成“【已打码：类别】”返回，不保存；结束本场时再打码一遍，原文不入平台。
- 结束本场（finish）：授权未签回拒绝（A104，与访谈纪要录入同一关口）、严格保护拒绝；程序整理内部纪要（I-xx，只写角色不写姓名），
  观察记 O-xx；本场逐题记录落成一次已确认的会议回流（A103 meetings，kind onsite、类别 H），
  “要证据”的题 → 刷新事件 collection（⑦ 催收，A108 消费），并把答案池里该题待确认事实标待补证；
  与自评冲突（答案池冲突或顾问现场点了“与自评不一致”）→ 刷新事件 issues（⑨ 访谈后补充，A110 消费）。
- 六期 #1090 C11 访谈记录锁（框架 v0.5 D8）：场次 = 项目 + 日期 + 受访角色，同时只一人写。lock 取锁兼心跳
  （LOCK_TTL 秒内不续期自动释放），锁在别人手上 409 并告诉在谁手上；离线自动保存后重新上线带 resume，以后上线者为准
  接管，返回 merge_with 提示与前一位持锁人的记录合并；结束本场须持锁或无人持锁，结束即释放。锁只在进程内存
  （后端单进程，见 Dockerfile；重启即全部释放，不影响已保存的数据），不建表、不进审计（只有接管记 onsite.lock_takeover）。
审计只记角色数、题数、计数和命中类别，不记题面、纪要和观察原文。
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Evidence, Meeting, MeetingEvent, MeetingItem, Project, SurveyAnswer, SurveyQuestion, User
from ..services import guard
from . import evidence as ev_svc
from . import interview_plan as iplan
from . import survey
from ..core.errors import ServiceError

PICKS = {"yes": "符合", "partial": "部分", "no": "不符合", "unclear": "不清楚", "evidence": "要证据"}
CATEGORY = "H"
MASK = "【此处已打码】"
_SPLIT = re.compile(r"([，。；;！？!?\n]+)")
MAX_NOTE = 2000
MAX_ITEMS = 60
FOLLOW = {
    "yes": "请举一个最近的实例，并说明记录保存在哪里",
    "partial": "哪些范围已经做到、哪些还没有？缺口的原因是什么？",
    "no": "目前靠什么方式替代？有没有整改计划和时间？",
    "unclear": "这项由谁负责？可以请哪位同事会后补充？",
    "evidence": "请会后提供相关制度、记录或截图（不含口令、密钥、IP 规划、个人信息），平台会进资料催收",
}


LOCK_TTL = 300                       # 秒：持锁人这么久没心跳，锁自动释放


@dataclass
class _Lock:
    username: str
    name: str
    seen: float


_LOCKS: dict[tuple[int, str, str], _Lock] = {}
_LOCKS_MU = threading.Lock()


def _clock() -> float:
    return time.monotonic()


def _key(project: Project, role: str, day: date) -> tuple[int, str, str]:
    return project.id, day.isoformat(), role.strip()


def _live(key: tuple[int, str, str]) -> _Lock | None:
    lk = _LOCKS.get(key)
    if lk is not None and _clock() - lk.seen > LOCK_TTL:
        _LOCKS.pop(key, None)
        return None
    return lk


def _held_msg(lk: _Lock) -> str:
    return f"本场记录锁在 {lk.name} 手上，同一场次同时只能一人记录；请对方结束本场或释放后再接手"


class OnsiteError(ServiceError, ValueError):
    pass


def _gate(db: Session, user: User, project: Project, action: str) -> None:
    """严格保护与授权未签回（A104）拒绝：与访谈纪要录入同一关口。"""
    try:
        ev_svc._refuse_strict(db, user, project, action)
        ev_svc._require_auth(db, user, project, action)
    except ev_svc.EvidenceError as e:
        db.commit()
        raise OnsiteError(e.status, e.detail) from None


def mask_text(text: str) -> tuple[str, list[str]]:
    """命中机密级的整句（按标点、换行切）换成“【此处已打码】”，连同“口令：”这类引导词一起去掉；
    返回打码后文字与命中类别名（类别不写进正文，免得类别名里的“口令”再被当成引导词）。"""
    labels: set[str] = set()
    for _ in range(3):
        result = guard.check(text)
        if not result.blocked:
            return text, sorted(labels)
        labels |= {f.label for f in result.findings}
        parts = _SPLIT.split(text)
        out, pos = [], 0
        for part in parts:
            end = pos + len(part)
            hit = not _SPLIT.fullmatch(part) and any(f.start < end and f.end > pos for f in result.findings)
            out.append(MASK if hit else part)
            pos = end
        text = "".join(out)
    return MASK, sorted(labels)


def mask(db: Session, user: User, project: Project, text: str) -> dict:
    _gate(db, user, project, "onsite.mask")
    masked, labels = mask_text(text)
    if labels:
        audit.record(db, actor=user.username, action="onsite.mask", result="masked", project_code=project.code,
                     categories=labels, chars=len(text))
        db.commit()
    return {"text": masked, "masked": bool(labels), "categories": labels}


def _done(db: Session, project: Project, day: date) -> set[str]:
    return set(db.scalars(select(Evidence.interviewee_role).where(
        Evidence.project_id == project.id, Evidence.kind == "interview", Evidence.occurred_on == day)))


def today(db: Session, project: Project, body: dict, day: date) -> dict:
    plan = iplan.schedule_for(project, body)
    done = _done(db, project, day)
    sessions = [{**s, "done": s["role"] in done} for s in plan["sessions"] if s["date"] == day.isoformat()]
    return {"date": day.isoformat(), "sessions": sessions,
            "counts": {"sessions": len(sessions), "done": sum(s["done"] for s in sessions)}}


def _card(db: Session, project: Project, role: str) -> dict:
    out = iplan.outline(db, project, [role])
    card = next((c for c in out["cards"] if c["role"] == role), None)
    if card is None:
        raise OnsiteError(404, "提纲里没有这个受访角色")
    return card


def _prompts(db: Session, project: Project, qids: set[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for row in survey.pool(db, project):
        if row["qid"] not in qids:
            continue
        tips: list[dict] = []
        if row["status"] == "conflict":
            n = len({a.value for a in row["answers"] if a.kind == "closed"})
            tips.append({"kind": "conflict", "text": f"答案池里这题有 {n} 种不同答案（自评、资料或其他受访者），现场请核对以哪个为准"})
        for a in row["answers"]:
            if a.kind == "closed" and a.channel == "self_assess" and a.fact_status not in ("superseded",):
                label = survey.option_label(db, a.qid, a.value)
                tips.append({"kind": "self_assess", "text": f"自评（{a.respondent_role}）答：{label or a.value}"})
        if row["status"] == "evidence":
            tips.append({"kind": "evidence", "text": "已在催客户补证"})
        if tips:
            out[row["qid"]] = tips
    return out


def _controls(db: Session, qids: set[str]) -> dict[str, str]:
    rows = db.execute(select(SurveyQuestion.qid, SurveyQuestion.control).where(SurveyQuestion.qid.in_(qids)))
    return {q: c for q, c in rows}


def _suggest(qid: str, control: str, prompts: list[dict], related: list[dict]) -> dict[str, list[str]]:
    """追问建议（程序规则）：点选 → 通用追问 + 与自评冲突时的核对 + 同控制项的追问题。"""
    conflict = [t["text"] for t in prompts if t["kind"] in ("conflict", "self_assess")]
    same = [r["text"] for r in related if r["qid"] != qid and control and r.get("control") == control][:2]
    out: dict[str, list[str]] = {}
    for k in PICKS:
        tips = [FOLLOW[k]]
        if conflict and k != "evidence":
            tips.append(f"与自评核对：{conflict[0]}——以哪个为准、依据是什么？")
        if k in ("partial", "no", "unclear"):
            tips += same
        out[k] = tips
    return out


def _entries(db: Session, controls: set[str]) -> dict[str, list[dict]]:
    """控制项 → 挂在其上的现行知识条目（编号与标题，不给正文）；control_ids 存控制项或检查点编号，取前三段比对。"""
    from ..models import KbItem, KbVersion

    out: dict[str, list[dict]] = {}
    if not controls:
        return out
    rows = db.execute(select(KbItem.doc_id, KbItem.control_ids, KbVersion.title)
                      .join(KbVersion, KbVersion.id == KbItem.current_version_id)
                      .where(KbItem.retired.is_(False), KbItem.classification != "restricted")
                      .order_by(KbItem.doc_id))
    for doc, ids, title in rows:
        for c in {".".join(str(x).split(".")[:3]) for x in ids or []} & controls:
            out.setdefault(c, []).append({"doc_id": doc, "title": title})
    return out


def observe_guide(db: Session, project: Project, role: str = "") -> dict:
    """观察要点抽屉（issue 1687 第 2 项，演示 v10 2793）：按场次（观察区域）列完整要点与知识条目。
    要点口径同 view 的 observation_points（现场要看 + 关键控制项，按题去重），不加“现场查看：”前缀。"""
    cards = iplan.outline(db, project, [role] if role else None)["cards"]
    if role:
        cards = [c for c in cards if c["role"] == role]
    areas = []
    for card in cards:
        seen: set[str] = set()
        pts = []
        for i in card["observe"] + [q for q in card["main"] if q["key_control"]]:
            if i["qid"] not in seen:
                seen.add(i["qid"])
                pts.append(i)
        if pts:
            areas.append({"area": card["role"], "points": pts})
    controls = _controls(db, {i["qid"] for a in areas for i in a["points"]})
    entries = _entries(db, {c for c in controls.values() if c})
    for a in areas:
        a["points"] = [{"qid": i["qid"], "text": i["text"], "key_control": bool(i.get("key_control")),
                        "control": controls.get(i["qid"], ""), "entries": entries.get(controls.get(i["qid"], ""), [])}
                       for i in a["points"]]
        a["count"] = len(a["points"])
    return {"areas": areas}


def view(db: Session, project: Project, role: str) -> dict:
    card = _card(db, project, role)
    qids = {i["qid"] for k in ("main", "followup", "observe", "deep_dive") for i in card[k]}
    controls = _controls(db, qids)
    prompts = _prompts(db, project, qids)
    followups = [{**i, "control": controls.get(i["qid"], "")} for i in card["followup"]]
    questions = [{**i, "control": controls.get(i["qid"], ""), "prompts": prompts.get(i["qid"], []),
                  "suggestions": _suggest(i["qid"], controls.get(i["qid"], ""), prompts.get(i["qid"], []), followups)}
                 for i in card["main"]]
    seen: set[str] = set()
    points = []
    for i in card["observe"] + [q for q in card["main"] if q["key_control"]]:
        if i["qid"] in seen:
            continue
        seen.add(i["qid"])
        points.append({"qid": i["qid"], "control": controls.get(i["qid"], ""), "text": f"现场查看：{i['text']}"})
    return {"role": role, "manager": card["manager"], "minutes": card["minutes"], "purpose": card["purpose"],
            "derived_from": card.get("derived_from"), "picks": [{"key": k, "label": v} for k, v in PICKS.items()],
            "questions": questions, "followup": followups, "observation_points": points,
            "counts": {"questions": len(questions), "observation_points": len(points),
                       "prompts": sum(len(v) for v in prompts.values())}}


def _minutes(role: str, day: date, rows: list[dict], obs: list[dict], extra: str) -> str:
    lines = [f"现场访谈内部纪要（{day.isoformat()}，受访角色：{role}）", "仅供内部使用；由平台按现场点选整理，不含姓名。", "",
             "一、逐题记录"]
    for n, r in enumerate(rows, 1):
        tail = f"：{r['note']}" if r["note"] else ""
        flag = "（与自评不一致）" if r["conflict"] else ""
        lines.append(f"{n}. [{r['qid']}] {r['text']} —— {PICKS[r['pick']]}{flag}{tail}")
    if obs:
        lines += ["", "二、现场观察"] + [f"- {o['code']} {o['text']}" for o in obs]
    need = [r for r in rows if r["pick"] == "evidence"]
    if need:
        lines += ["", "三、待补证（进资料催收）"] + [f"- [{r['qid']}] {r['text']}" for r in need]
    clash = [r for r in rows if r["conflict"]]
    if clash:
        lines += ["", "四、需访谈后澄清（与自评冲突）"] + [f"- [{r['qid']}] {r['text']}" for r in clash]
    if extra:
        lines += ["", "五、其他要点", extra]
    return "\n".join(lines)


def lock(db: Session, user: User, project: Project, role: str, day: date, resume: bool = False) -> dict:
    """取锁 / 心跳。resume：离线自动保存后重新上线，以后上线者为准接管并提示合并。"""
    _gate(db, user, project, "onsite.lock")
    role = role.strip()
    if not role or len(role) > 32:
        raise OnsiteError(422, "受访角色必填，不超过 32 字（写角色不写姓名）")
    key = _key(project, role, day)
    with _LOCKS_MU:
        lk = _live(key)
        other = lk if lk is not None and lk.username != user.username else None
        if other is not None and not resume:
            raise OnsiteError(409, _held_msg(other))
        _LOCKS[key] = _Lock(user.username, user.display_name or user.username, _clock())
    if other is not None:
        audit.record(db, actor=user.username, action="onsite.lock_takeover", result="allowed",
                     project_code=project.code, day=day.isoformat(), previous=other.username)
        db.commit()
    return {"role": role, "day": day.isoformat(), "holder": user.display_name or user.username, "mine": True,
            "ttl": LOCK_TTL, "merge_with": other.name if other is not None else None,
            "merge_hint": f"你离线期间 {other.name} 接手记录过本场，以你的记录为准，请与对方的记录核对合并"
            if other is not None else ""}


def unlock(user: User, project: Project, role: str, day: date) -> None:
    key = _key(project, role, day)
    with _LOCKS_MU:
        lk = _live(key)
        if lk is not None and lk.username == user.username:
            _LOCKS.pop(key, None)


def finish(db: Session, user: User, project: Project, role: str, day: date, picks: list[dict],
           observations: list[dict], extra: str = "") -> dict:
    action = "onsite.finish"
    _gate(db, user, project, action)
    role = role.strip()
    if not role or len(role) > 32:
        raise OnsiteError(422, "受访角色必填，不超过 32 字（写角色不写姓名）")
    with _LOCKS_MU:
        lk = _live(_key(project, role, day))
    if lk is not None and lk.username != user.username:
        raise OnsiteError(409, _held_msg(lk))
    if not picks:
        raise OnsiteError(422, "本场还没有点选任何题")
    if len(picks) > MAX_ITEMS or len(observations) > MAX_ITEMS:
        raise OnsiteError(422, f"一场最多 {MAX_ITEMS} 题、{MAX_ITEMS} 条观察")
    card = _card(db, project, role)
    texts = {i["qid"]: i["text"] for k in ("main", "followup", "observe", "deep_dive") for i in card[k]}
    prompts = _prompts(db, project, set(texts))
    labels: set[str] = set()

    def clean(t: str) -> str:
        t = (t or "").strip()[:MAX_NOTE]
        out, hit = mask_text(t)
        labels.update(hit)
        return out

    rows: list[dict] = []
    for p in picks:
        qid, pick = str(p.get("qid", "")), str(p.get("pick", ""))
        if qid not in texts:
            raise OnsiteError(422, f"{qid[:32]} 不在这个角色的提纲里")
        if pick not in PICKS:
            raise OnsiteError(422, "点选只能是：" + " / ".join(PICKS.values()))
        clash = bool(p.get("conflict")) or any(t["kind"] == "conflict" for t in prompts.get(qid, []))
        rows.append({"qid": qid, "text": texts[qid], "pick": pick, "note": clean(p.get("note", "")), "conflict": clash})
    obs_in = [(str(o.get("qid", "")), clean(o.get("text", ""))) for o in observations]
    obs_in = [(q, t) for q, t in obs_in if t]
    extra = clean(extra)

    obs: list[dict] = []
    for qid, text in obs_in:
        title = f"{role} 现场观察" + (f"：{texts[qid][:40]}" if qid in texts else "")
        e = ev_svc.add_note(db, user, project, "observation", title, text, occurred_on=day)
        obs.append({"qid": qid, "code": e.code, "text": text})
    note = ev_svc.add_note(db, user, project, "interview", f"{day.isoformat()} 现场访谈纪要（内部）",
                           _minutes(role, day, rows, obs, extra), interviewee_role=role, occurred_on=day)

    now = utcnow()
    m = Meeting(project_id=project.id, kind="onsite", status="confirmed", created_by=user.username,
                confirmed_by=user.username, confirmed_at=now)
    db.add(m)
    db.flush()
    obs_by_q = {o["qid"]: o["code"] for o in obs}
    self_label = {q: next((t["text"] for t in ts if t["kind"] == "self_assess"), "") for q, ts in prompts.items()}
    to_collection, to_issues = [], []
    for r in rows:
        tail = f"：{r['note']}" if r["note"] else ""
        item = MeetingItem(meeting_id=m.id, category=CATEGORY, key=r["qid"][:32], label=r["text"][:64],
                           suggested=self_label.get(r["qid"], ""), source=obs_by_q.get(r["qid"], note.code),
                           result=r["pick"], value=f"现场{PICKS[r['pick']]}{tail}", decided_by=user.username,
                           decided_at=now)
        db.add(item)
        db.flush()
        if r["pick"] == "evidence":
            db.add(MeetingEvent(project_id=project.id, meeting_id=m.id, item_id=item.id, target="collection",
                                status="open"))
            to_collection.append(r["qid"])
        if r["conflict"]:
            db.add(MeetingEvent(project_id=project.id, meeting_id=m.id, item_id=item.id, target="issues",
                                status="open"))
            to_issues.append(r["qid"])
    flagged = 0
    for a in db.scalars(select(SurveyAnswer).where(SurveyAnswer.project_id == project.id,
                                                   SurveyAnswer.qid.in_(to_collection or [""]),
                                                   SurveyAnswer.kind == "closed",
                                                   SurveyAnswer.fact_status == "pending")):
        a.fact_status, a.spot_check = "evidence", ""
        flagged += 1
    counts = {"questions": len(rows), "observations": len(obs), "to_collection": len(to_collection),
              "to_issues": len(to_issues), "facts_need_evidence": flagged}
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 meeting=m.id, evidence=note.code, masked_categories=sorted(labels), **counts)
    db.commit()
    unlock(user, project, role, day)
    return {"interview": note.code, "observations": [{"qid": o["qid"], "code": o["code"]} for o in obs],
            "meeting_id": m.id, "to_collection": to_collection, "to_issues": to_issues,
            "masked_categories": sorted(labels), "counts": counts}
