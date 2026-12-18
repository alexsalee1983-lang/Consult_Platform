"""客户会议回流通用件（六期 A103，`docs/项目交付整体框架.md` v0.3 第一节原则 3、第三节 A～G 表）。

每次客户会议“会前材料 → 会上确认 → 会后回流刷新”。先落 ④ 启动会（kickoff），⑬ 中期汇报、⑰ 方案评审复用同一套
（清单 CATALOG 按会议类型加，刷新规则不变）。

- 建会：按清单逐项建确认项；建议值取已核对合同要点卡（contract_checks.card_input）与立项（档位），A102 会前清单
  做好后改从它取；没有来源的建议值留空，来源标“待补”。同类会议未确认前不重复建。
- 逐项点选（项目成员）：confirm 确认 / change 改为…（必须写改后值）/ pending 待定；改后值过机密级检测。
- 导入纪要：咨询协调 Agent（经 agents/call.py，后台任务）对项抽取结果预填，标 draft（待核对），人再点一次才算核对；
  纪要正文抽完即删。
- 影响预览（preview）：列出确认后将刷新的下游，不落库。
- 确认（只有本项目项目经理）：每项都已点选、没有待核对项才能确认；确认后程序刷新——
  A 范围改了 → D2～D5 已写的章标“需更新”（loops.on_upstream_change，A81 连线）；
  F 合同外需求 → 变更单候选（requirements.save_change_orders，A73，项目经理在需求页处理）；
  待定项 → 问题清单（刷新事件 issues，A110 ⑨ / A122 消费）；
  E 档位与签署人 → 授权台账（刷新事件 auth_ledger，A104 台账视图 meeting_updates 带出，提示项目经理核对）；
  B 周期、C 接口人、D 调研、G 沟通机制 → 刷新事件 plan / directory / collection，留给 A122、A106、A108 消费。
审计只记会议编号、项编号、类别、结果、计数和长度，不记建议值、改后值和纪要原文。
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass

from sqlalchemy import Select, delete, select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import allowed, audit
from ..core.db import SessionLocal, utcnow
from ..core.permissions import membership
from ..models import Meeting, MeetingEvent, MeetingItem, Project, User
from ..services import gateway, guard, jobs, storage
from . import bulk, contract_checks, evidence, loops, meeting_reflow, requirements
from ..core.errors import ServiceError


@dataclass(frozen=True)
class Spec:
    category: str
    key: str
    label: str
    card: tuple[str, ...] = ()          # 建议值取要点卡的哪些字段（checks.yaml 键）


KINDS = {"kickoff": "启动会", "midterm": "中期汇报", "review": "方案评审会", "onsite": "现场访谈",
         "closing": "结项汇报会", "monthly": "月度例会",
         "interview": "访谈", "observe": "观察", "tech": "技术验证"}   # v3.5 5.15 现场调研场次，规则在 research.py   # onsite：A109 结束本场时直接建成已确认
PAGES = {"kickoff": "n1-meet", "midterm": "n3-meet", "review": "n4-meet", "closing": "n5-meet", "monthly": "mm",
         "onsite": "n2-run"}     # A188（N-01）：会议类别 → 工序会议页（54-v4），任务卡、本周会议、下次会议共用


def page(kind: str) -> str:
    return PAGES.get(kind, "plan")
CATEGORIES = {"A": "范围", "B": "周期", "C": "接口人", "D": "调研", "E": "数据与授权", "F": "期望与约束",
              "G": "沟通机制", "H": "现场访谈",
              "K": "发现", "L": "新增章节", "M": "口径",     # K～M：⑬ 中期汇报回流（A113，app/project/d4_midterm.py）；H 已给 A109 现场访谈
              "R": "评审意见",                                # R：⑰ 方案评审回流（A117，app/project/plan_review.py）
              "S": "结项", "N": "例会",                       # S、N：#1146 结项汇报会、月度例会（深度交付）
              "W": "会上记录",                                # W：issue 1231 会上记录（我方笔记本，不投屏、不算确认项）
              "Z": "追加更正"}                                # Z：A167 已开的会只读，纪要只能追加更正（correct()）
CATALOG: dict[str, tuple[Spec, ...]] = {"kickoff": (
    Spec("A", "scope_org", "组织范围（部门、分支、子公司）", ("in_scope",)),
    Spec("A", "scope_system", "系统与业务范围"),
    Spec("A", "basis", "对标依据"),
    Spec("A", "exclusions", "不包含", ("out_of_scope",)),
    Spec("A", "deliverables", "交付件与验收标准", ("deliverables", "acceptance")),
    Spec("B", "start", "开工日与周期", ("period",)),
    Spec("B", "milestones", "里程碑", ("milestones",)),
    Spec("B", "blackout", "客户不可用时段（封网、年终决算、节假日）"),
    Spec("B", "onsite_window", "现场窗口"),
    Spec("B", "report_nodes", "汇报节点"),
    Spec("C", "client_lead", "客户项目负责人", ("roles",)),
    Spec("C", "daily_contact", "日常接口人"),
    Spec("C", "line_contacts", "各条线接口人"),
    Spec("C", "exec_audience", "高层汇报对象"),
    Spec("C", "decision", "决策机制"),
    Spec("D", "interviewees", "受访角色与人员"),
    Spec("D", "observe", "现场观察对象"),
    Spec("D", "materials", "资料清单（有 / 无 / 替代、提供人、日期）"),
    Spec("D", "selfeval_by", "自评由谁填"),
    Spec("E", "tier", "档位（标准 / 严格）"),
    Spec("E", "signer", "授权书签署人与日期"),
    Spec("E", "transfer", "资料传递方式"),
    Spec("E", "take_away", "资料能否带离现场"),
    Spec("F", "focus", "关注重点与痛点", ("goal",)),
    Spec("F", "ongoing", "在建项目与已有成果"),
    Spec("F", "extra_requests", "合同外额外需求"),
    Spec("F", "sensitive", "口径敏感点"),
    Spec("F", "success", "成功标准"),
    Spec("G", "cadence", "例会与周报频率"),
    Spec("G", "channels", "沟通渠道"),
    Spec("G", "escalation", "问题升级路径"),
), "closing": (                         # #1146 结项汇报会（54-v4 n5-meet）：验收单签回 = 关口③，在收尾页验收对照
    Spec("S", "recap", "项目回顾（会议、访谈、事实）"),
    Spec("S", "top_gaps", "主要差距与整改建议（前 5 项）"),
    Spec("S", "deliverables", "交付件清单与验收标准", ("deliverables", "acceptance")),
    Spec("S", "next_steps", "后续建议（整改第一季度）"),
    Spec("S", "acceptance_sheet", "关口③ 验收单签回"),
    Spec("F", "extra_requests", "合同外额外需求"),
), "monthly": (                         # #1146 月度例会（深度交付，54-v4 mm）：议题 = 进展、逾期回收、变更、下月客户会
    Spec("N", "progress", "本月节点进展与风险"),
    Spec("D", "overdue", "逾期回收（客户答应补的资料）"),
    Spec("N", "changes", "本月变更"),
    Spec("B", "next_meetings", "下月客户会安排"),
    Spec("F", "extra_requests", "合同外额外需求"),
)}
D3_KIND = "d3_client"                    # 六期 A111 D3 客户确认轮次借用本表，不进会议回流（app/project/d3_confirm.py）
RESULTS = {"confirm": "确认", "change": "改为…", "pending": "待定"}
CORRECTION, CORRECTION_KEY = "Z", "correction"
NOTE, NOTE_KEY = "W", "note"
RESULT_NAMES = {**RESULTS, "correction": "追加更正", "note": "会上记录"}
MISSING, CARD_SOURCE, PROJECT_SOURCE = "待补", "合同要点卡", "立项"
TIER_NAMES = {"standard": "标准保护", "strict": "严格保护"}
# 确认（或改）后写刷新事件给谁；A 范围走“需更新”，F 合同外需求走变更单候选，待定项一律进问题清单
TARGETS = {"B": ("plan",), "C": ("directory", "collection"), "D": ("plan", "collection"), "E": ("auth_ledger",),
           "G": ("plan",), "N": ("plan",)}
TARGET_NAMES = {"plan": "主计划", "directory": "通讯录", "collection": "催收计划", "issues": "问题清单",
                "auth_ledger": "授权台账"}
EXTRA_KEY = "extra_requests"
SOURCE = "启动会回流"                    # 变更单来源（change_orders.source 16 字以内）
SOURCES = {"kickoff": SOURCE, "closing": "结项汇报回流", "monthly": "月度例会回流"}
UPSTREAM = "启动会回流范围变更"
# 范围变化影响的交付件（验收表第 9 行“范围加组织后 D2～D5 标需更新”）：D2 读 D1（freeze.UPSTREAM，A81 连线），
# D3 现状按组织范围取证，D4、D5 随之；D6～D8 经 D5 冻结点与签署影响卡跟进，不在这里重复标
SCOPE_STALE = ("D2", "D3", "D4", "D5")
# #1175 D07（54-v4 m5）：结项汇报会按 A119 验收对照逐条建确认项（交付件清单 + 验收标准），取代笼统的“交付件与验收标准”；
# 项目经理确认后，客户会上确认的条目回写收尾页验收对照勾选（A79 / A119 同一审计动作）。平台交付件那几条仍靠定稿签字。
ACCEPT_PREFIX, ACCEPT_SOURCE = "accept_", "验收对照"
MAX_VALUE = 2000
JOB_KIND = "project.meeting_minutes"
ACTION = "meeting.minutes"
AGENT = contract_checks.AGENT
_DCODE = re.compile(r"D\d+")


class MeetingError(ServiceError):
    pass


# ---- 建会与查询 ----

def _suggest(spec: Spec, card: dict[str, dict[str, str]], project: Project) -> tuple[str, str]:
    if spec.key == "tier" and project.tier in TIER_NAMES:
        return TIER_NAMES[project.tier], PROJECT_SOURCE
    vals = [card[k]["value"] for k in spec.card if k in card and card[k]["value"] and card[k]["status"] == "已核对"]
    return ("；".join(vals), CARD_SOURCE) if vals else ("", MISSING)


def open_meeting(db: Session, user: User, project: Project, kind: str) -> Meeting:
    if kind not in CATALOG:
        raise MeetingError(422, "会议类型只能是：" + "、".join(KINDS[k] for k in CATALOG))
    m = db.scalar(select(Meeting).where(Meeting.project_id == project.id, Meeting.kind == kind,
                                        Meeting.status == "open"))
    if m is not None:
        return m
    card = contract_checks.card_input(db, project)
    m = Meeting(project_id=project.id, kind=kind, status="open", created_by=user.username)
    db.add(m)
    db.flush()
    accept = _acceptance_rows(db, project) if kind == "closing" else []
    after = _after_keys(db, project) if kind == "kickoff" else set()
    n = 0
    for s in CATALOG[kind]:
        if s.key == "deliverables" and accept:
            for no, (k, text) in enumerate(accept, 1):
                db.add(MeetingItem(meeting_id=m.id, category=s.category, key=ACCEPT_PREFIX + k,
                                   label=f"验收对照 {no} · {text}"[:64], suggested=text, source=ACCEPT_SOURCE))
            n += len(accept)
            continue
        value, source = _suggest(s, card, project)
        late = s.key in after                    # issue 1342：会前打“会后”的项开会即记待定，进回收基线与离线确认表
        db.add(MeetingItem(meeting_id=m.id, category=s.category, key=s.key, label=s.label, suggested=value,
                           source=source, result="pending" if late else "",
                           decided_by=user.username if late else "", decided_at=utcnow() if late else None))
        n += 1
    audit.record(db, actor=user.username, action="meeting.create", result="allowed", project_code=project.code,
                 meeting=m.id, kind=kind, items=n)
    db.commit()
    return m


def _acceptance_rows(db: Session, project: Project) -> list[tuple[str, str]]:
    from . import acceptance_check

    t = acceptance_check.table(db, project)
    return [(r["key"], r["text"]) for r in t["deliverables"] + t["criteria"]]


def _tickable(db: Session, project: Project) -> set[str]:
    """会上确认能回写勾选的条目：验收标准（A79）与交付件清单里的项目管理任务（A119）。"""
    from . import acceptance_check, closeout

    return {i["key"] for i in closeout.acceptance_items(db, project)} | acceptance_check.task_keys(db, project)


def list_meetings(db: Session, project: Project) -> list[Meeting]:
    return list(db.scalars(select(Meeting).where(Meeting.project_id == project.id, Meeting.kind != D3_KIND)
                           .order_by(Meeting.id.desc())))


def get_meeting(db: Session, project: Project, mid: int) -> Meeting | None:
    m = db.get(Meeting, mid)
    return m if m is not None and m.project_id == project.id and m.kind != D3_KIND else None


def items(db: Session, m: Meeting) -> list[MeetingItem]:
    return list(db.scalars(select(MeetingItem).where(MeetingItem.meeting_id == m.id).order_by(MeetingItem.id)))


def item_out(i: MeetingItem) -> dict:
    return {"id": i.id, "category": i.category, "category_name": CATEGORIES[i.category], "key": i.key,
            "label": i.label, "suggested": i.suggested, "source": i.source, "result": i.result,
            "result_name": RESULT_NAMES.get(i.result, ""), "value": i.value, "draft": i.draft,
            "decided_by": i.decided_by, "decided_at": i.decided_at.isoformat() if i.decided_at else None,
            **meeting_reflow.item_extra(i)}       # 六期 A222：速记标签、去向、记为变更、行动项


def meeting_out(db: Session, m: Meeting, with_items: bool = True) -> dict:
    out = {"id": m.id, "kind": m.kind, "kind_name": KINDS.get(m.kind, m.kind), "status": m.status,
           "created_by": m.created_by, "created_at": m.created_at.isoformat() if m.created_at else None,
           "confirmed_by": m.confirmed_by, "confirmed_at": m.confirmed_at.isoformat() if m.confirmed_at else None,
           "reflowed_by": m.reflowed_by, "reflowed_at": m.reflowed_at.isoformat() if m.reflowed_at else None,
           "reflow_at": m.reflowed_at.isoformat() if m.reflowed_at else "",          # A228 前端读这个键
           "tag_names": [{"key": k, "name": v} for k, v in meeting_reflow.TAGS.items()]}
    if with_items:
        from . import meeting_returns

        out["items"] = [item_out(i) for i in items(db, m)]
        out["returns"] = meeting_returns.rows(db, db.get(Project, m.project_id), m)   # issue 1342：固定回流材料状态
    return out


# ---- 逐项点选 ----

def _generic(m: Meeting) -> None:
    """清单不在 CATALOG 里的会议（⑬ 中期汇报回流）有自己的点选与刷新规则，不走这里。"""
    if m.kind not in CATALOG:
        raise MeetingError(409, f"{KINDS.get(m.kind, m.kind)}回流在对应工作页处理")


def mark(db: Session, user: User, project: Project, m: Meeting, iid: int, result: str, value: str = "") -> MeetingItem:
    item = db.get(MeetingItem, iid)
    if item is None or item.meeting_id != m.id or item.category in (NOTE, CORRECTION):
        raise MeetingError(404, "确认项不存在")
    _generic(m)
    if m.status != "open":
        raise MeetingError(409, "这次会议的回流已确认，不能再改")
    if result not in RESULTS:
        raise MeetingError(422, "结果只能是确认、改为…或待定")
    value = (value or "").strip()
    if result == "change" and not value:
        raise MeetingError(422, "选“改为…”要写改后的值")
    if len(value) > MAX_VALUE:
        raise MeetingError(422, f"改后值不超过 {MAX_VALUE} 字")
    if value and guard.check(value).blocked:
        audit.record(db, actor=user.username, action="meeting.mark", result="blocked", project_code=project.code,
                     meeting=m.id, item=item.id, reason="guard")
        db.commit()
        raise MeetingError(422, "改后值命中机密级检测，没有保存（勿填口令、密钥、IP 规划、个人信息样本）")
    item.result, item.value, item.draft = result, value if result != "confirm" else "", False
    item.decided_by, item.decided_at = user.username, utcnow()
    audit.record(db, actor=user.username, action="meeting.mark", result="allowed", project_code=project.code,
                 meeting=m.id, item=item.id, category=item.category, choice=result, length=len(value))
    db.commit()
    db.refresh(item)
    return item


# ---- 会上记录（issue 1231）：只在我方笔记本显示，不投屏、不算确认项，会后作纪要素材 ----

def note(db: Session, user: User, project: Project, m: Meeting, text: str) -> MeetingItem:
    """会开着时记一条会上记录。原文是项目区内容，不进审计（只记长度）。"""
    _generic(m)
    if m.status != "open":
        raise MeetingError(409, "这次会议的回流已确认，会上记录不能再加；有出入请在纪要里追加更正")
    text = (text or "").strip()
    if not text:
        raise MeetingError(422, "记录内容不能为空")
    if len(text) > MAX_VALUE:
        raise MeetingError(422, f"记录内容不超过 {MAX_VALUE} 字")
    if guard.check(text).blocked:
        audit.record(db, actor=user.username, action="meeting.note", result="blocked", project_code=project.code,
                     meeting=m.id, reason="guard")
        db.commit()
        raise MeetingError(422, "记录内容命中机密级检测，没有保存（勿填口令、密钥、IP 规划、个人信息样本）")
    try:                                          # 六期 A222：严格保护项目条目只存占位符（工序 v2 13.5 第 3 条）
        meeting_reflow.check_text(project, text)
    except meeting_reflow.ReflowError as e:
        raise MeetingError(e.status, e.detail) from e
    row = MeetingItem(meeting_id=m.id, category=NOTE, key=NOTE_KEY, label="会上记录", result="note", value=text,
                      decided_by=user.username, decided_at=utcnow())
    db.add(row)
    db.flush()
    audit.record(db, actor=user.username, action="meeting.note", result="allowed", project_code=project.code,
                 meeting=m.id, item=row.id, length=len(text))
    db.commit()
    db.refresh(row)
    return row


# ---- 已开的会：只能追加更正（六期 A167） ----

def correct(db: Session, user: User, project: Project, m: Meeting, text: str, iid: int | None = None) -> MeetingItem:
    """已确认的会议只读：原确认项不改，追加一条“追加更正”（可挂在某一项上）。更正原文是项目区内容，不进审计。"""
    if m.status == "open":
        raise MeetingError(409, "会议回流还没确认，直接改确认项即可，不用追加更正")
    text = (text or "").strip()
    if not text:
        raise MeetingError(422, "更正内容不能为空")
    if len(text) > MAX_VALUE:
        raise MeetingError(422, f"更正内容不超过 {MAX_VALUE} 字")
    target = None
    if iid is not None:
        target = db.get(MeetingItem, iid)
        if target is None or target.meeting_id != m.id or target.category in (CORRECTION, NOTE):
            raise MeetingError(404, "确认项不存在")
    if guard.check(text).blocked:
        audit.record(db, actor=user.username, action="meeting.correction", result="blocked", project_code=project.code,
                     meeting=m.id, reason="guard")
        db.commit()
        raise MeetingError(422, "更正内容命中机密级检测，没有保存（勿填口令、密钥、IP 规划、个人信息样本）")
    label = f"更正：{target.label}" if target is not None else "更正：纪要整体"
    row = MeetingItem(meeting_id=m.id, category=CORRECTION, key=CORRECTION_KEY, label=label[:64],
                      source=str(target.id) if target is not None else "", result="correction", value=text,
                      decided_by=user.username, decided_at=utcnow())
    db.add(row)
    db.flush()
    audit.record(db, actor=user.username, action="meeting.correction", result="allowed", project_code=project.code,
                 meeting=m.id, item=row.id, target=target.id if target is not None else None, length=len(text))
    db.commit()
    db.refresh(row)
    return row


# ---- 影响预览与确认 ----

def _final(i: MeetingItem) -> str:
    return i.value if i.result == "change" or i.category == "H" else i.suggested     # H：A109 现场记录，value 是现场结论


def ref(kind: str, category: str, key: str) -> str:
    """issue 1335：清单编号（如 C4 = 接口人第 4 项），按 CATALOG 顺序；不在清单里的项返回空。"""
    keys = [s.key for s in CATALOG.get(kind, ()) if s.category == category]
    return f"{category}{keys.index(key) + 1}" if key in keys else ""


def impact(category: str) -> str:
    """issue 1335（54-v4 m1-offline“将刷新：…”）：这一类确认项定下来后刷新哪些下游，与 _effects 同一张 TARGETS。"""
    names = [TARGET_NAMES[t] for t in TARGETS.get(category, ())]
    return "、".join(["范围相关交付件"] + names if category == "A" else names)


def _effects(db: Session, project: Project, rows: list[MeetingItem]) -> list[dict]:
    """确认后将刷新的下游（不落库）。"""
    out: list[dict] = []
    scope = [i for i in rows if i.category == "A" and i.result == "change"]
    if scope:
        written = [d.code for d in project.deliverables if d.code in SCOPE_STALE
                   and any(s.current_version > 0 and not s.stale_reason for s in d.sections)]
        out.append({"kind": "stale", "items": [i.key for i in scope], "deliverables": written,
                    "text": f"范围有变化：{('、'.join(written) + ' 已写的章标“需更新”') if written else '下游交付件还没写正文，无需标记'}"})
    for i in rows:
        if i.result == "pending":
            out.append({"kind": "event", "target": "issues", "item": i.key,
                        "text": f"“{i.label}”待定，进问题清单"})
            continue
        if i.key.startswith(ACCEPT_PREFIX) and i.result == "confirm":
            out.append({"kind": "acceptance", "item": i.key, "text": f"“{i.label}”会上确认，回写收尾 › 验收对照"})
            continue
        if i.key == EXTRA_KEY and _final(i).strip():
            out.append({"kind": "change_order", "item": i.key, "text": "合同外需求成变更单候选，项目经理在需求页处理"})
        for t in TARGETS.get(i.category, ()):
            out.append({"kind": "event", "target": t, "item": i.key,
                        "text": f"“{i.label}”刷新到{TARGET_NAMES[t]}"})
    return out


def preview(db: Session, project: Project, m: Meeting) -> dict:
    rows = items(db, m)
    return {"effects": _effects(db, project, rows), "unmarked": sum(1 for i in rows if not i.result),
            "drafts": sum(1 for i in rows if i.draft)}


def confirm_blocked(db: Session, project: Project, user: User) -> str | None:
    """六期 F1：确认回流的角色校验，confirm 与 allowed_actions 共用。"""
    return allowed.not_manager(db, project, user, "会议回流只有本项目项目经理能确认")


def meeting_actions(m: Meeting, blocked: str | None) -> dict:
    return allowed.pack({"confirm": blocked} if m.status == "open" and m.kind in CATALOG else {})


def confirm(db: Session, user: User, project: Project, m: Meeting) -> Meeting:
    action = "meeting.confirm"
    _generic(m)
    if why := confirm_blocked(db, project, user):
        audit.record(db, actor=user.username, action=action, result="denied", project_code=project.code,
                     meeting=m.id, reason="not_manager")
        db.commit()
        raise MeetingError(403, why)
    if m.status != "open":
        raise MeetingError(409, "这次会议的回流已确认")
    rows = items(db, m)
    drafts = sum(1 for i in rows if i.draft)
    if drafts:
        raise MeetingError(409, f"还有 {drafts} 项是纪要预填、待核对，逐项核对后再确认")
    unmarked = sum(1 for i in rows if not i.result)
    if unmarked:
        raise MeetingError(409, f"还有 {unmarked} 项没点选（确认 / 改为… / 待定）")
    effects = _effects(db, project, rows)
    by_key = {i.key: i for i in rows}
    stale = ticked = 0
    tickable = _tickable(db, project) if project.accepted_on is None else set()
    for e in effects:
        if e["kind"] == "stale" and e["deliverables"]:
            stale = loops.on_upstream_change(db, project, UPSTREAM, [(dc, None) for dc in e["deliverables"]])
        elif e["kind"] == "change_order":
            text = _final(by_key[e["item"]])
            dlv = [{"code": d.code, "title": d.title} for d in project.deliverables]
            order = contract_checks.change_order({"text": text, "deliverables": _DCODE.findall(text)}, dlv)
            requirements.save_change_orders(db, user, project, [order], SOURCES.get(m.kind, SOURCE))
        elif e["kind"] == "acceptance":
            from .closeout import ACCEPT_ACTION
            if (k := e["item"][len(ACCEPT_PREFIX):]) in tickable:    # 同 closeout.tick_acceptance，确认人已校验是项目经理
                audit.record(db, actor=user.username, action=ACCEPT_ACTION, result="allowed",
                             project_code=project.code, item=k, checked=True, meeting=m.id)
                ticked += 1
        elif e["kind"] == "event":
            db.add(MeetingEvent(project_id=project.id, meeting_id=m.id, item_id=by_key[e["item"]].id,
                                target=e["target"], status="open"))
    depts = 0
    if m.kind == "kickoff" and "line_contacts" in by_key and _final(by_key["line_contacts"]).strip():
        from . import source_map   # #1529：启动会回流的部门与接口人直接落全景干系人（调研准备矩阵列从此读）
        depts = source_map.from_kickoff(db, user, project, _final(by_key["line_contacts"]))
    m.status, m.confirmed_by, m.confirmed_at = "confirmed", user.username, utcnow()
    audit.record(db, actor=user.username, action=action, result="allowed", project_code=project.code,
                 meeting=m.id, effects=len(effects), stale_sections=stale, acceptance_ticked=ticked, departments=depts,
                 changed=sum(1 for i in rows if i.result == "change"),
                 pending=sum(1 for i in rows if i.result == "pending"))
    db.commit()
    db.refresh(m)
    return m


# ---- 刷新事件（消费方读） ----

def events(db: Session, project: Project, target: str = "") -> list[dict]:
    def q(ids: list[int]) -> Select:
        return (select(MeetingEvent, MeetingItem).join(MeetingItem, MeetingItem.id == MeetingEvent.item_id)
                .where(MeetingEvent.project_id.in_(ids)).order_by(MeetingEvent.id))
    got = bulk.rows(db, "meeting_events", project.id, lambda ids: bulk.group(db.execute(q(ids)).all(),
                                                                             lambda r: r[0].project_id))
    pairs = got if got is not None else db.execute(q([project.id]).where(MeetingEvent.target == target) if target
                                                   else q([project.id])).all()
    return [{"id": e.id, "meeting_id": e.meeting_id, "target": e.target, "target_name": TARGET_NAMES.get(e.target, ""),
             "status": e.status, "category": i.category, "key": i.key, "label": i.label, "result": i.result,
             "value": _final(i), "created_at": e.created_at.isoformat() if e.created_at else None}
            for e, i in pairs if not target or e.target == target]


def _after_keys(db: Session, project: Project) -> set[str]:
    """启动会“请您确认”会后项：产品基线默认（kickoff_pack.AFTER）叠加顾问会前改过的打标（issue 1342）。"""
    from . import kickoff_pack, meeting_returns

    marks = meeting_returns.where_map(db, project, "kickoff")
    return {s.key for s in CATALOG["kickoff"] if marks.get(s.key, "after" if s.key in kickoff_pack.AFTER else "on") == "after"}


def delete_for_project(db: Session, project_id: int) -> int:
    from . import meeting_returns

    meeting_returns.delete_for_project(db, project_id)
    mids = select(Meeting.id).where(Meeting.project_id == project_id)
    db.execute(delete(MeetingEvent).where(MeetingEvent.project_id == project_id))
    db.execute(delete(MeetingItem).where(MeetingItem.meeting_id.in_(mids)))
    return db.execute(delete(Meeting).where(Meeting.project_id == project_id)).rowcount or 0


# ---- 导入纪要（Agent 预填，待核对） ----

TASK = """

---

## 本次任务：会议纪要对项抽取确认结果

下面给你一份客户会议“请您确认”清单（每项带编号、类别、名称和平台建议值）和一份会议纪要（已经过机密级检测）。
只做对项抽取，不起草交付件：
- items：每个在纪要里有结论的项一条 {"id": 项编号, "result": "confirm"（客户确认建议值）/ "change"（改了）/
  "pending"（会上没定）, "value": 改后的值（result 为 change 时必填，其余可空）}；纪要没提到的项不要列。
只输出一个 JSON 对象 {"items": [...]}；不写口令、密钥、IP、个人联系方式，人员只写岗位；不出具或暗示测评、认证结论。
"""


def _message(rows: list[MeetingItem], text: str) -> str:
    lines = "\n".join(f"- [{i.id}] {i.category} {CATEGORIES[i.category]} · {i.label}：建议值 {i.suggested or '（待补）'}"
                      for i in rows if i.category not in (NOTE, CORRECTION))
    return f"请您确认清单：\n{lines}\n\n会议纪要：\n{text[:contract_checks.MAX_MINUTES_CHARS]}"


def _prefix(project: Project, m: Meeting, token: str) -> str:
    return f"{project.code}/meeting_minutes/{m.id}/{token}/"


def start_minutes(db: Session, user: User, project: Project, m: Meeting, filename: str, data: bytes) -> int:
    _generic(m)
    if m.status != "open":
        raise MeetingError(409, "这次会议的回流已确认，不能再导入纪要")
    try:
        text = evidence.extract_text(db, user, project, filename, data, action=ACTION, label="会议纪要",
                                     kinds=contract_checks.KINDS, kinds_msg=contract_checks.KINDS_MSG)
    except evidence.EvidenceError as e:
        raise MeetingError(e.status, e.detail) from None
    if not storage.enabled():
        raise MeetingError(503, "对象存储未启用，暂时不能导入纪要")
    prefix = _prefix(project, m, uuid.uuid4().hex)
    storage.put(evidence.AREA, prefix + "input.json", json.dumps({"text": text}, ensure_ascii=False).encode(),
                "application/json")
    job_id = jobs.enqueue(db, JOB_KIND, {"project": project.code, "user": user.username, "meeting": m.id,
                                         "prefix": prefix}, created_by=user.username, project_code=project.code,
                          max_attempts=2)
    audit.record(db, actor=user.username, action=ACTION, result="queued", project_code=project.code, meeting=m.id,
                 chars=len(text), digest=evidence.text_digest(text), job=job_id)
    db.commit()
    return job_id


def run_minutes(db: Session, user: User, project: Project, m: Meeting, prefix: str) -> dict:
    blob = json.loads(storage.get(evidence.AREA, prefix + "input.json"))
    rows = items(db, m)
    res = call.call(db, AGENT, _message(rows, blob["text"]), actor=user.username, extra=TASK, project=project,
                    parse=call.json_object)
    data = res.data if isinstance(res.data, dict) else {}
    by_id = {i.id: i for i in rows}
    filled = skipped = 0
    for a in data.get("items") or ():
        if not isinstance(a, dict):
            continue
        item, result = by_id.get(a.get("id")) if isinstance(a.get("id"), int) else None, str(a.get("result") or "")
        value = " ".join(str(a.get("value") or "").split())[:MAX_VALUE]
        if item is None or item.result or result not in RESULTS or (result == "change" and not value) \
                or (value and guard.check(value).blocked):
            skipped += 1                                 # 已人工点过的不覆盖；不合规的留给人点
            continue
        item.result, item.value, item.draft = result, value if result != "confirm" else "", True
        item.decided_by, item.decided_at = AGENT, utcnow()
        filled += 1
    storage.delete(evidence.AREA, prefix + "input.json")          # 纪要正文不留存
    return {"filled": filled, "skipped": skipped, "demo": bool(res.completion.demo)}


def minutes_state(db: Session, project: Project, m: Meeting) -> dict:
    from ..models import Job
    for job in db.scalars(select(Job).where(Job.kind == JOB_KIND, Job.project_code == project.code)
                          .order_by(Job.id.desc())):
        if json.loads(job.payload or "{}").get("meeting") == m.id:
            return {"status": job.status, "error": job.last_error}
    return {"status": "", "error": ""}


@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext) -> None:
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.code == payload.get("project", "")))
        user = db.scalar(select(User).where(User.username == payload.get("user", "")))
        if project is None or user is None or not user.is_active or membership(db, project.id, user.id) is None:
            raise jobs.JobError("发起人已不是项目成员或项目不存在", retry=False)
        m = get_meeting(db, project, int(payload.get("meeting") or 0))
        if m is None or m.status != "open":
            raise jobs.JobError("会议不存在或回流已确认", retry=False)
        try:
            out = run_minutes(db, user, project, m, str(payload.get("prefix", "")))
        except (gateway.GatewayError, call.OutputInvalid, call.AgentUnavailable, call.QualificationBlocked) as e:
            db.rollback()
            audit.record(db, actor=user.username, action=ACTION, result="error", project_code=project.code,
                         meeting=m.id, reason=type(e).__name__)
            db.commit()
            raise jobs.JobError(f"抽取失败（{type(e).__name__}），可重新导入或逐项点选", retry=False) from e
        audit.record(db, actor=user.username, action=ACTION, result="allowed", project_code=project.code,
                     meeting=m.id, **out)
        db.commit()
