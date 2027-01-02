"""六期 A198（#1442）：通知中心与未读数。

- 通知 = 推送给本人的待办卡，与左栏角标同一口径（六期 C3）：默认只推“今天必须”（含超时升级），
  个人设置选“每张卡都推送”时推全部本人可处理的卡；别人卡住的不推。条目直接取“我的任务”待办表（A195），不另建表。
- 已读按卡记（kind:ref_id[:batch]），存会话所在的 Redis（单测为内存），每人最多 SEEN_CAP 条、保留 SEEN_TTL；
  丢了只会让已办卡重新显示未读，不影响待办本身。不记原文：只存卡的编号。
- 总成 6.8 A3、附录 F.6：只发通知不建卡的消息（kind 不进“我的任务”）——补齐回通知：本人是文件负责人的章节，
  写正文时知识不能写 / 勉强、现在可写，同项目每日合并一条（键带日期）；重写后消失。已签署的交付件不动。
- 附录 F.6 勿扰（#1822）：个人时段（北京时间，默认 20:00～08:00）、周末全天，或本人是进行中场次（live / wrap_pending）
  的主问或记录人时勿扰；勿扰只不弹提示条，卡和计数照常。时段存 users 表（迁移 0117），换设备一致。
"""
from __future__ import annotations

import json
import threading
from datetime import UTC, date, datetime, timedelta

from sqlalchemy.orm import Session

from ..core import clock
from ..core import sessions
from ..core.permissions import BUSINESS_ROLES, SYS_ADMIN, roles_of
from sqlalchemy import select

from ..models import Deliverable, DeliverableSection, Meeting, SectionVersion, User
from . import my_tasks as mt

BJ = timedelta(hours=8)          # 北京时间固定 UTC+8，无夏令时
DUTY_STATUS = ("live", "wrap_pending")
DUTY_TTL = timedelta(hours=12)  # 场次忘了收尾也不会一直勿扰
SEEN_CAP = 500
SEEN_TTL = 30 * 86400
LIST_LIMIT = 50

_mem: dict[int, list[str]] = {}
_lock = threading.Lock()


def key(t: mt.Task) -> str:
    return f"{t.kind}:{t.ref_id}" + (f":{t.batch}" if t.batch else "")


def _redis():  # noqa: ANN202
    return getattr(sessions.get_store(), "r", None)


def seen(user_id: int) -> list[str]:
    r = _redis()
    if r is None:
        with _lock:
            return list(_mem.get(user_id, []))
    raw = r.get(f"notify_seen:{user_id}")
    return json.loads(raw) if raw else []


def mark_read(user_id: int, keys: list[str]) -> None:
    """把这些卡记为已读（新的排在后面，超过上限丢最早的）。"""
    old = [k for k in seen(user_id) if k not in set(keys)]
    new = (old + list(dict.fromkeys(keys)))[-SEEN_CAP:]
    r = _redis()
    if r is None:
        with _lock:
            _mem[user_id] = new
        return
    r.set(f"notify_seen:{user_id}", json.dumps(new), ex=SEEN_TTL)


def pushed(db: Session, user: User) -> list[mt.Task]:
    """推送给本人的卡（按“我的任务”排序，同一张卡只出一次）。无业务角色、非系统管理员的没有。"""
    if not roles_of(db, user.id) & (set(BUSINESS_ROLES) | {SYS_ADMIN}):
        return []
    tasks = [t for t in mt.summary(db, user)["tasks"] if not t.blocked]
    if (user.notify_mode or "urgent") != "all":
        tasks = [t for t in tasks if t.layer == "today"]
    out: dict[str, mt.Task] = {}
    for t in tasks + kb_updated(db, user):
        out.setdefault(key(t), t)
    return list(out.values())


KB_UPDATED = "kb_updated"


def kb_updated(db: Session, user: User, today: date | None = None) -> list[mt.Task]:
    """补齐回通知（总成 6.8 A3）：本人负责的文件里“知识有更新 · 重写本章”的章，每项目每日一条。
    先按当前版本记下的 kb_status 预筛（不能写 / 勉强），有候选的项目才对账，免得每次推送都跑对账。"""
    from . import kb_writable, meeting_reflow

    live = mt._memberships(db, user)
    if not live:
        return []
    codes = {m.project_id: m.code for m in live}
    managed = {m.project_id for m in live if m.project_role == mt.PROJECT_MANAGER}
    rows = db.execute(select(Deliverable, SectionVersion.sources)
                      .join(DeliverableSection, DeliverableSection.deliverable_id == Deliverable.id)
                      .join(SectionVersion, (SectionVersion.section_id == DeliverableSection.id)
                            & (SectionVersion.version == DeliverableSection.current_version))
                      .where(Deliverable.project_id.in_(codes), Deliverable.status != "signed")).all()
    cand: dict[int, Deliverable] = {}
    for d, src in rows:
        if str((src or {}).get("kb_status", "")) in ("weak", "blocked"):
            cand[d.id] = d
    mine: dict[int, list[Deliverable]] = {}
    for d in cand.values():
        owner = meeting_reflow.file_owner(db, d)
        if owner == user.username or (not owner and d.project_id in managed):
            mine.setdefault(d.project_id, []).append(d)
    day = f"{today or clock.today():%Y%m%d}"
    out: list[mt.Task] = []
    for pid, ds in sorted(mine.items()):
        p = ds[0].project
        hits = [(d, s["seq"]) for d in sorted(ds, key=lambda x: x.code)
                for s in kb_writable.deliverable_view(db, p, d)["sections"] if s["kb_updated"]]
        if not hits:
            continue
        code, first = codes[pid], hits[0][0]
        where = "、".join(f"{d.code} 第 {seq} 章" for d, seq in hits[:3]) + (" 等" if len(hits) > 3 else "")
        out.append(mt.Task(kind=KB_UPDATED, ref_id=pid, batch=day, project_code=code, layer="note",
                           link=f"/project/{code}/docs?d={first.code}",
                           title=f"知识有更新：{len(hits)} 章已补齐为可写，可重写（{where}）"))
    return out


def state(db: Session, user: User) -> tuple[list[mt.Task], set[str], int]:
    """(推送的卡, 已读集合, 未读数)。"""
    tasks = pushed(db, user)
    read = set(seen(user.id))
    return tasks, read, sum(key(t) not in read for t in tasks)


def week7(tasks: list[mt.Task], today: date | None = None) -> dict[str, list]:
    """#2620（me“近 7 天通知”）：推送卡按产生日（北京时间）分日计数，要你动手 = today 层，其余为推进；
    数全部推送卡（不受列表 LIST_LIMIT 截断），没有产生时间的卡不计。"""
    end = today or clock.today()
    days = [end - timedelta(days=6 - i) for i in range(7)]
    idx = {d: i for i, d in enumerate(days)}
    act, go = [0] * 7, [0] * 7
    for t in tasks:
        if not t.created_ts:
            continue
        i = idx.get(clock.today(datetime.fromtimestamp(t.created_ts, UTC)))
        if i is not None:
            (act if t.layer == "today" else go)[i] += 1
    return {"days": [f"{d:%m-%d}" for d in days], "action": act, "progress": go}


def unread(db: Session, user: User) -> int:
    return state(db, user)[2]


def now() -> datetime:
    return datetime.now(UTC)


def _mins(s: str) -> int:
    return int(s[:2]) * 60 + int(s[3:5])


def in_quiet(at: datetime, q_from: str, q_to: str, weekend: bool) -> bool:
    """at（带时区）按北京时间是否落在勿扰时段或周末；起止相同表示不设时段，可跨夜。"""
    t = at.astimezone(UTC) + BJ
    if weekend and t.weekday() >= 5:
        return True
    m, a, b = t.hour * 60 + t.minute, _mins(q_from), _mins(q_to)
    if a == b:
        return False
    return a <= m < b if a < b else m >= a or m < b


def on_duty(db: Session, user: User, at: datetime) -> bool:
    """本人是本人所在项目进行中场次的主问或记录人（只读场次数据，规则见 app/project/research.py）。"""
    from .research import SESSION_KINDS

    pids = [m.project_id for m in mt._memberships(db, user)]
    if not pids:
        return False
    rows = db.scalars(select(Meeting.started_at).where(
        Meeting.project_id.in_(pids), Meeting.kind.in_(SESSION_KINDS), Meeting.status.in_(DUTY_STATUS),
        (Meeting.lead == user.username) | (Meeting.scribe == user.username))).all()
    return any(s is None or (s if s.tzinfo else s.replace(tzinfo=UTC)) > at - DUTY_TTL for s in rows)


def quiet_state(db: Session, user: User) -> tuple[bool, str]:
    """(是否勿扰, 原因 duty 场次值守 / weekend 周末 / hours 个人时段 / "" 不勿扰)。"""
    at = now()
    if on_duty(db, user, at):
        return True, "duty"
    q_from, q_to = user.quiet_from or "20:00", user.quiet_to or "08:00"
    weekend = user.quiet_weekend is not False
    if weekend and in_quiet(at, "00:00", "00:00", True):
        return True, "weekend"
    if in_quiet(at, q_from, q_to, False):
        return True, "hours"
    return False, ""
