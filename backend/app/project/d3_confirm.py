"""六期 A111：⑩ D3 事实清单客户确认（`docs/项目交付整体框架.md` ⑩；利旧 A60 待补证、A103 会议回流表，不建表）。

- 事实来源：答案池里已定（人工确认 / 自动确认）与待补证（A60）的封闭题事实，每题一条，写“题面：选项（可观察状态）”；
  证据编号取同题资料预填候选记下的证据编号，待补证的写“待补证”。另收 A110 ⑨ 访谈后补充的决定记录
  （确认卡 kind=POST_INTERVIEW_KIND 已处理的，标题 + 结论）。只含事实与证据编号，
  不含评分、差距、风险等判断。
- 一轮确认 = 一条 Meeting（kind=KIND，不出现在客户会议回流清单）+ 每条事实一条 MeetingItem（category D、key 为题号或 C-确认卡号、
  suggested 为事实、source 为证据编号、result 为客户意见或处理结果、value 为异议说明 / 修改后的事实）。
- 导出（项目成员）：没有进行中的轮次就开一轮，收进上一轮已确认之外的事实；进行中的轮次补进新出现的事实。
  Excel 版式按 A107 思路最小版（XlsxWriter 本地生成）：第一张“事实清单”（首行标记与轮次号、编号列隐藏、
  “您的意见”下拉认可 / 有异议、异议说明列黄底），第二张“封面与填写说明”（含勿填口令、密钥、IP 规划、个人信息提示）。
- 导入（项目成员）：按隐藏编号逐条对上本轮确认项，编号对不上的行不认（计 skipped）；异议说明过机密级检测，
  任一条命中整份拒收、不落库；文件不保存。
- 逐条处理异议：evidence 补证（仍未闭环，补证后再选修改或认可）/ change 修改（写修改后的事实，过机密级检测，
  D3 已写的章标“需更新”）/ accept 认可（客户经说明后认可原事实）。全部闭环（认可、修改、客户认可）后本轮自动确认。
- 检查：closeout.d3_missing 调 missing()——新流程项目（intake）或开过确认轮次的项目，收尾结项清单要本清单全部闭环
  （#2493，负责人 12-30：调研 → 分析只看回收六条，本项从分析 → 设计移到收尾，不卡阶段推进）。
审计只记轮次号、编号、计数和长度，不记事实、异议说明原文。
"""
from __future__ import annotations

import io

import xlsxwriter
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..models import Confirmation, Meeting, MeetingItem, Project, User
from ..models.survey import SurveyAnswer, SurveyQuestion
from ..services import guard
from . import loops, meetings, post_interview, selfeval, survey
from .survey import SurveyError

KIND = meetings.D3_KIND
POST_INTERVIEW_KIND = post_interview.KIND       # A110 ⑨ 决定记录（确认卡 kind），由 post_interview 生产
MARK = "CP-D3-CONFIRM"
HEADER = ("编号", "序号", "控制项", "事实", "证据编号", "您的意见", "异议说明")
AGREE, DISPUTE = "认可", "有异议"
RESULTS = {"agree": "客户认可", "dispute": "有异议", "evidence": "补证中", "change": "已修改", "accept": "认可"}
RESOLVED = ("agree", "change", "accept")
ACTIONS = ("evidence", "change", "accept")
EVIDENCE_PENDING = "待补证"
NOT_EXPORTED = "D3 事实清单还没导出客户确认版"
MAX_NOTE = 2000
COVER = (
    "D3 事实清单（客户确认版）填写说明",
    "本清单只列调研中记录的事实与对应证据编号，不含任何评价或结论。",
    "请在“您的意见”列逐条选择“认可”或“有异议”；有异议的请在“异议说明”列写明实际情况。",
    "请不要修改、删除 A 列（隐藏的编号列）和第一行；不要增删列。新增的行不会被识别。",
    "请勿填写口令、密钥、IP 地址规划、网络拓扑、个人信息或业务数据样本。",
)


class ConfirmError(SurveyError):
    pass


# ---- 事实 ----

def facts(db: Session, project: Project) -> list[dict]:
    """当前可交客户确认的事实：[{key, control, fact, evidence}]，按题号；再接访谈后补充的决定记录。"""
    rows = survey.list_answers(db, project)
    by_q: dict[str, list[SurveyAnswer]] = {}
    for a in rows:
        if a.kind == "closed":
            by_q.setdefault(a.qid, []).append(a)
    qs = {q.qid: q for q in db.scalars(select(SurveyQuestion).where(SurveyQuestion.qid.in_(by_q)))}
    out: list[dict] = []
    for qid in sorted(by_q):
        group = by_q[qid]
        fact = next((a for a in group if a.fact_status in ("confirmed", "auto")), None) \
            or next((a for a in group if a.fact_status == "evidence"), None)
        if fact is None or not fact.value:
            continue
        q = qs.get(qid)
        label = next((o["label"] for o in (q.options if q else []) if o["key"] == fact.value), fact.value)
        codes = [c for a in group if a.channel == "prefill" for c in a.text.split("、") if c]
        ev = EVIDENCE_PENDING if fact.fact_status == "evidence" else "、".join(dict.fromkeys(codes))
        out.append({"key": qid, "control": fact.control, "fact": f"{q.text if q else qid}：{label}", "evidence": ev})
    for c in db.scalars(select(Confirmation).where(Confirmation.project_id == project.id,
                                                   Confirmation.kind == POST_INTERVIEW_KIND,
                                                   Confirmation.status == "resolved").order_by(Confirmation.id)):
        out.append({"key": f"C-{c.id}", "control": "访谈后补充",
                    "fact": f"{c.title}：{c.resolution}" if c.resolution else c.title, "evidence": ""})
    return out


# ---- 轮次 ----

def rounds(db: Session, project: Project) -> list[Meeting]:
    return list(db.scalars(select(Meeting).where(Meeting.project_id == project.id, Meeting.kind == KIND)
                           .order_by(Meeting.id)))


def _items(db: Session, m: Meeting) -> list[MeetingItem]:
    return list(db.scalars(select(MeetingItem).where(MeetingItem.meeting_id == m.id).order_by(MeetingItem.id)))


def _confirmed_keys(db: Session, rs: list[Meeting]) -> set[str]:
    return {i.key for m in rs if m.status == "confirmed" for i in _items(db, m)}


def client_confirmed(db: Session, project: Project) -> set[str]:
    """六期 #1186：客户已在确认轮次里确认过的事实（题号）；这些事实只读，要改须客户再确认。"""
    return _confirmed_keys(db, rounds(db, project))


def _open_round(db: Session, user: User, project: Project) -> Meeting:
    """进行中的轮次（没有就开一轮），补进上一轮已确认之外的新事实。不提交。"""
    rs = rounds(db, project)
    done = _confirmed_keys(db, rs)
    m = next((r for r in rs if r.status == "open"), None)
    have = {i.key for i in _items(db, m)} if m else set()
    new = [f for f in facts(db, project) if f["key"] not in done and f["key"] not in have]
    if m is None:
        if not new:
            last = next((r for r in reversed(rs) if r.status == "confirmed"), None)
            if last is None:
                raise ConfirmError(422, "还没有可交客户确认的事实（答案池里没有已确认或待补证的事实）")
            return last
        m = Meeting(project_id=project.id, kind=KIND, status="open", created_by=user.username)
        db.add(m)
        db.flush()
    for f in new:
        db.add(MeetingItem(meeting_id=m.id, category="D", key=f["key"][:32], label=f["control"][:64],
                           suggested=f["fact"], source=f["evidence"][:32]))
    db.flush()
    return m


def export_xlsx(db: Session, user: User, project: Project) -> tuple[Meeting, bytes]:
    m = _open_round(db, user, project)
    rows = _items(db, m)
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    head = wb.add_format({"bold": True, "border": 1, "text_wrap": True})
    wrap = wb.add_format({"text_wrap": True, "valign": "top", "border": 1})
    fill = wb.add_format({"text_wrap": True, "valign": "top", "border": 1, "bg_color": "#FFF2CC"})
    ws = wb.add_worksheet("事实清单")
    ws.write_row(0, 0, [MARK, str(m.id), f"{project.code} D3 事实清单（客户确认版）"])
    ws.write_row(1, 0, list(HEADER), head)
    for n, i in enumerate(rows, 1):
        ws.write_row(1 + n, 0, [i.key, n, i.label, i.suggested, i.source], wrap)
        ws.write_row(1 + n, 5, ["", ""], fill)
    if rows:
        ws.data_validation(2, 5, 1 + len(rows), 5, {"validate": "list", "source": [AGREE, DISPUTE]})
    ws.set_column(0, 0, 18, None, {"hidden": True})
    ws.set_column(1, 1, 6)
    ws.set_column(2, 2, 16)
    ws.set_column(3, 3, 60)
    ws.set_column(4, 5, 14)
    ws.set_column(6, 6, 40)
    ws.freeze_panes(2, 0)
    cover = wb.add_worksheet("封面与填写说明")
    cover.set_column(0, 0, 90)
    for n, line in enumerate(COVER):
        cover.write(n, 0, line, head if n == 0 else None)
    wb.close()
    audit.record(db, actor=user.username, action="d3.client_export", result="ok", project_code=project.code,
                 round=m.id, items=len(rows))
    db.commit()
    return m, buf.getvalue()


def _reject(db: Session, user: User, project: Project, reason: str, detail: str) -> ConfirmError:
    audit.record(db, actor=user.username, action="d3.client_import", result="blocked", project_code=project.code,
                 reason=reason)
    db.commit()
    return ConfirmError(422, detail)


def _close_if_done(m: Meeting, rows: list[MeetingItem], user: User) -> None:
    if rows and all(i.result in RESOLVED for i in rows):
        m.status, m.confirmed_by, m.confirmed_at = "confirmed", user.username, utcnow()


def import_feedback(db: Session, user: User, project: Project, data: bytes) -> dict:
    """客户填回的 Excel：首行标记与轮次号须对上进行中的轮次，按隐藏编号逐条对上；文件不保存。"""
    table = selfeval.read_xlsx(data)
    meta = (table[0] if table else []) + ["", ""]
    m = next((r for r in rounds(db, project) if r.status == "open"), None)
    if meta[0] != MARK or m is None or meta[1] != str(m.id):
        raise _reject(db, user, project, "round", "不是本项目进行中的 D3 客户确认版（首行标记或轮次号对不上）")
    by_key = {i.key: i for i in _items(db, m)}
    picked: list[tuple[MeetingItem, str, str]] = []
    skipped = 0
    for r in table[2:]:
        r = (r + [""] * 7)[:7]
        opinion, note = r[5].strip(), r[6].strip()
        item = by_key.get(r[0].strip())
        if item is None:
            skipped += bool(any(x.strip() for x in r))
            continue
        if opinion not in (AGREE, DISPUTE):
            continue
        if len(note) > MAX_NOTE:
            raise _reject(db, user, project, "too_long", f"异议说明每条不超过 {MAX_NOTE} 字，整份未收")
        if note and guard.check(note).blocked:
            raise _reject(db, user, project, "guard",
                          "异议说明含机密级内容，整份未收（勿填口令、密钥、IP 规划、个人信息样本）")
        picked.append((item, opinion, note))
    now = utcnow()
    for item, opinion, note in picked:
        if item.result in ("evidence", "change", "accept"):      # 已在处理的不被重导覆盖
            continue
        item.result = "agree" if opinion == AGREE else "dispute"
        item.value = note if opinion == DISPUTE else ""
        item.decided_by, item.decided_at = user.username, now
    _close_if_done(m, list(by_key.values()), user)
    out = {"round": m.id, "agree": sum(o == AGREE for _, o, _ in picked),
           "dispute": sum(o == DISPUTE for _, o, _ in picked), "skipped": skipped, "status": m.status}
    audit.record(db, actor=user.username, action="d3.client_import", result="ok", project_code=project.code,
                 **out, note_length=sum(len(n) for _, _, n in picked))
    db.commit()
    return out


def resolve(db: Session, user: User, project: Project, iid: int, action: str, value: str = "") -> MeetingItem:
    item = db.get(MeetingItem, iid)
    m = db.get(Meeting, item.meeting_id) if item is not None else None
    if item is None or m is None or m.project_id != project.id or m.kind != KIND:
        raise ConfirmError(404, "确认项不存在")
    if m.status != "open":
        raise ConfirmError(409, "这一轮客户确认已全部闭环，不能再改")
    if action not in ACTIONS:
        raise ConfirmError(422, "处理方式只能是补证、修改或认可")
    if item.result not in ("dispute", "evidence"):
        raise ConfirmError(409, "只有客户有异议或补证中的事实需要处理")
    value = (value or "").strip()
    if action == "change":
        if not value:
            raise ConfirmError(422, "选“修改”要写修改后的事实")
        if len(value) > MAX_NOTE:
            raise ConfirmError(422, f"修改后的事实不超过 {MAX_NOTE} 字")
        if guard.check(value).blocked:
            audit.record(db, actor=user.username, action="d3.client_resolve", result="blocked",
                         project_code=project.code, round=m.id, item=item.id, reason="guard")
            db.commit()
            raise ConfirmError(422, "修改后的事实命中机密级检测，没有保存")
        item.value = f"{item.value}\n修改为：{value}" if item.value else f"修改为：{value}"
        loops.on_upstream_change(db, project, f"事实 {item.key} 客户确认后修改", [("D3", None)])
    item.result, item.decided_by, item.decided_at = action, user.username, utcnow()
    _close_if_done(m, _items(db, m), user)
    audit.record(db, actor=user.username, action="d3.client_resolve", result="ok", project_code=project.code,
                 round=m.id, item=item.id, key=item.key, choice=action, length=len(value), status=m.status)
    db.commit()
    db.refresh(item)
    return item


# ---- 状态与关口 ----

def item_out(i: MeetingItem) -> dict:
    return {"id": i.id, "key": i.key, "control": i.label, "fact": i.suggested, "evidence": i.source,
            "result": i.result, "result_name": RESULTS.get(i.result, "未回"), "value": i.value,
            "resolved": i.result in RESOLVED, "decided_by": i.decided_by,
            "decided_at": i.decided_at.isoformat() if i.decided_at else None}


def state(db: Session, project: Project) -> dict:
    rs = rounds(db, project)
    m = next((r for r in rs if r.status == "open"), None) or (rs[-1] if rs else None)
    rows = _items(db, m) if m else []
    counts = {"total": len(rows), "unanswered": sum(not i.result for i in rows),
              **{k: sum(i.result == k for i in rows) for k in RESULTS}}
    gap = missing(db, project)
    return {"round": m.id if m else None, "status": m.status if m else "", "counts": counts,
            "items": [item_out(i) for i in rows], "missing": gap, "done": not gap}


def missing(db: Session, project: Project) -> list[str]:
    """收尾结项清单还差的事（#2493 从分析 → 设计后移，closeout.d3_missing）：没导出过（有事实时）、本轮有未回或未闭环的、上一轮确认后又出现的新事实。"""
    rs = rounds(db, project)
    current = {f["key"][:32] for f in facts(db, project)}
    if not rs:
        return [NOT_EXPORTED] if current else []
    out: list[str] = []
    m = next((r for r in rs if r.status == "open"), None)
    if m is not None:
        rows = _items(db, m)
        unanswered = sum(not i.result for i in rows)
        open_ = sum(i.result in ("dispute", "evidence") for i in rows)
        if unanswered:
            out.append(f"D3 客户确认版还有 {unanswered} 条客户未回")
        if open_:
            out.append(f"D3 客户异议还有 {open_} 条未处理（补证 / 修改 / 认可）")
    covered = _confirmed_keys(db, rs) | ({i.key for i in _items(db, m)} if m else set())
    new = len(current - covered)
    if new:
        out.append(f"有 {new} 条新事实还没交客户确认")
    return out
