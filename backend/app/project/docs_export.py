"""issue 2048（六期 v10 对齐，交付管理 › 交付件总表 A-6-3、交付设置 › 客户会议）：逐份起草 / 复核 / 签署人与两张导出表。

- 逐份人（people，get_project 的 deliverables[] 用）：起草 = 最近一次写入正文的人（Agent 写入记“Agent · 某某审”，某某 = 发起的顾问）；
  复核 = 最近一次逐章审阅或知识专家审阅通过的人；签署 = 已签 / 补签的签署人，未签时为本项目项目经理（签署人 = 项目经理，同 quality.sign）。
  取不到的留空，前端按项目角色推。显示名优先 display_name，没有用用户名。
- 交付件总表（docs_table）：编号（隐藏列）、交付件、名称、状态、起草、复核、签署、所用模板、最近更新；不出正文。
- 客户会议表（client_meetings）：编号（隐藏列，会名）、序号、会议、日期、阶段、说明；跳过的不列，改动理由不出（内部内容）。
- 两张表都有隐藏的“_编号”表（项目、表类别），XlsxWriter 本地生成（已装依赖），文件不保存；
  导出经 client_files.register 自动登记（审计 client_file.export 只记类别、大小、哈希），客户会议表即“已外发”。
"""
from __future__ import annotations

import io
from zoneinfo import ZoneInfo

import xlsxwriter
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Deliverable, DeliverableSection, Project, SectionVersion, SignOff, User
from . import client_meetings, template_rebase
from .loops import managers
from .quality import EXPERT_APPROVE, SECTION_REVIEW

TZ = ZoneInfo("Asia/Shanghai")
STATUS = {"not_started": "未开始", "drafting": "起草中", "review": "待签署", "signed": "已签署"}
DOCS_HEAD = ["编号", "交付件", "名称", "状态", "起草", "复核", "签署", "所用模板", "最近更新"]
MEETING_HEAD = ["编号", "序号", "会议", "日期", "阶段", "说明"]
META = "_编号"


def _names(db: Session, usernames: set[str]) -> dict[str, str]:
    if not usernames:
        return {}
    return {u: (n or u) for u, n in db.execute(select(User.username, User.display_name)
                                                .where(User.username.in_(usernames)))}


def people(db: Session, p: Project) -> dict[str, dict[str, str]]:
    """{交付件编号: {drafter, reviewer, signer}}；一次取齐，按 id 顺序后者覆盖前者。"""
    by_id = {d.id: d.code for d in p.deliverables}
    draft: dict[str, tuple[str, str]] = {}
    for code, author, agent in db.execute(
            select(Deliverable.code, SectionVersion.author, SectionVersion.agent_code)
            .join(DeliverableSection, DeliverableSection.deliverable_id == Deliverable.id)
            .join(SectionVersion, SectionVersion.section_id == DeliverableSection.id)
            .where(Deliverable.project_id == p.id).order_by(SectionVersion.id)):
        draft[code] = (author, agent)
    review: dict[str, str] = {}
    sign: dict[str, str] = {}
    for did, action, actor in db.execute(select(SignOff.deliverable_id, SignOff.action, SignOff.actor)
                                         .where(SignOff.project_id == p.id).order_by(SignOff.id)):
        if action in (SECTION_REVIEW, EXPERT_APPROVE):
            review[by_id.get(did, "")] = actor
        elif action in ("sign", "resign"):
            sign[by_id.get(did, "")] = actor
    pm = next(iter(managers(db, p)), "")
    names = _names(db, ({a for a, _ in draft.values()} | set(review.values()) | set(sign.values()) | {pm}) - {""})
    out = {}
    for d in p.deliverables:
        author, agent = draft.get(d.code, ("", ""))
        who = names.get(author, author)
        out[d.code] = {"drafter": (f"Agent · {who}审" if agent else who) if author else "",
                       "reviewer": names.get(review.get(d.code, ""), review.get(d.code, "")),
                       "signer": names.get(sign.get(d.code) or pm, sign.get(d.code) or pm)}
    return out


def _book(head: list[str], rows: list[list[str]], title: str, code: str, kind: str) -> bytes:
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True, "strings_to_formulas": False})
    bold = wb.add_format({"bold": True})
    ws = wb.add_worksheet(title)
    ws.write_row(0, 0, head, bold)
    for i, r in enumerate(rows, 1):
        ws.write_row(i, 0, r)
    ws.set_column(0, 0, None, None, {"hidden": True})
    ws.set_column(1, len(head) - 1, 16)
    ws.freeze_panes(1, 0)
    meta = wb.add_worksheet(META)
    meta.write_row(0, 0, ["项目", "表"])
    meta.write_row(1, 0, [code, kind])
    meta.hide()
    wb.close()
    return buf.getvalue()


def _dnum(code: str) -> tuple[int, str]:
    return (int(code[1:]), code) if code[1:].isdigit() else (999, code)


def docs_table(db: Session, user: User, p: Project) -> tuple[str, bytes]:
    who = people(db, p)
    tpl = {x["code"]: x["template"] for x in template_rebase.updates(db, user, p)["all"]}
    rows = []
    for d in sorted(p.deliverables, key=lambda x: _dnum(x.code)):
        w = who[d.code]
        rows.append([d.code, d.code, d.title, STATUS.get(d.status, d.status), w["drafter"], w["reviewer"],
                     w["signer"], tpl.get(d.code, ""),
                     d.updated_at.astimezone(TZ).strftime("%Y-%m-%d %H:%M") if d.updated_at else ""])
    return f"{p.code}-交付件总表.xlsx", _book(DOCS_HEAD, rows, "交付件总表", p.code, "docs_table")


def meetings_table(db: Session, p: Project) -> tuple[str, bytes]:
    rows = []
    for x in client_meetings.items(db, p):
        if x["arrangement"] == "skipped":
            continue
        rows.append([x["name"], str(len(rows) + 1), x["name"], x["date"] or "待定", x["stage"], x["label"]])
    return f"{p.code}-客户会议表.xlsx", _book(MEETING_HEAD, rows, "客户会议表", p.code, "client_meetings")
