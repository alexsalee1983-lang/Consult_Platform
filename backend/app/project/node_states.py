"""六期 工序 v2（issue 1498）：节点状态——每页顶部“该谁动手”状态行与左栏状态灯的单一来源。

《工序作业设计 v2》4.1 / 4.2：后端保留节点状态机 blocked 等前置 / drafting Agent 起草中 / review 待人处理 /
client 待客户 / done 已定稿，外加 stale“需更新”；前端按当前用户角色翻译成说法。全部由现有数据读时推导，不建表、不落库：
- 交付件状态（not_started / drafting / review / signed，整份去掉的不算）；
- 客户侧未回的件（pm_line.chase：签署后未收到客户确认、会后回流材料、自评包、授权书签回）→ 待客户；
- 会议（已确认的会算已开）、项目阶段（关口已过 → 已定稿，当前 → 作业中，未到 → 等前置）；
- 待我处理数 = /api/my-tasks 里本项目、本人可处理的卡按链接落到哪个子项（与左栏、驾驶舱同一口径，A188）；
- 需更新：章节已标“需更新”的（loops.on_upstream_change），加上读时比对——上游交付件在本稿最后写入之后又改过（freeze.UPSTREAM）。
- 截止日：主计划里程碑（会名认节点，认不出按阶段，pm_line.meeting_page）。
- A248（总成 2.12 ①④）：时点 today 取全局时点（app/core/clock.py，服务器北京时间），节点 overdue = 截止日早于时点且
  还有子项未定稿；范围变更纳入后待补签（scope_ripple.resign_due）在启动材料子项“需更新”列一条。
只给代号、标题、计数和日期，不含正文。
"""
from __future__ import annotations

from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from sqlalchemy.orm import Session

from ..core import clock
from ..core.db import aware
from ..models import Deliverable, Project, User
from . import customizations, depth, freeze, meeting_returns, meetings, my_tasks, pm_line, scope_ripple

# 与前端 frontend/src/cockpit/navTree.js 的 NODES 一致（路由段即子项键）
STD: list[tuple[str, str, list[tuple[str, str]]]] = [
    ("n0", "立项", [("p0-facts", "全景")]),   # issue 2013（总成 9.2）：立项三页并入项目全景
    ("n1", "启动会", [("n1-mat", "材料"), ("n1-meet", "会议")]),
    ("n2", "现场访谈", [("n2-prep", "调研准备"), ("n2-run", "现场调研")]),   # A237（总成 5.13）：回收、技术验证是现场调研的页签
    # issue 2024（60-v10 NAV）：事实 / 报告 / 材料并成“中期材料”一页内页签，方案与制度 / 材料并成“方案材料”一页内页签
    ("n3", "中期汇报", [("n3-report", "材料"), ("n3-meet", "会议")]),
    ("n4", "方案评审", [("n4-plan", "材料"), ("n4-meet", "会议")]),
    ("n5", "结项汇报", [("n5-slides", "材料"), ("n5-meet", "会议"), ("n5-close", "收尾")]),
]
DEEP = list(STD)
DEEP.insert(4, ("n3m", "月度例会", [("mm", "例会")]))
NODES = {"standard": STD, "deep": DEEP}
STEP_DELIV = {"n1-mat": ("D1",), "n2-prep": ("D2",), "n3-report": ("D3", "D4"),
              "n4-plan": ("D5", "D6", "D7"), "n5-slides": ("D8",)}
GATE = {"n0": -1, "n1": 0, "n2": 1, "n3": 2, "n3m": 2, "n4": 3, "n5": 4}   # 节点所在阶段（PHASES 下标）
MEET_KIND = {seg: kind for kind, seg in meetings.PAGES.items() if seg != "n2-run"}
PM_SEGS = {"p0-facts", "n1-meet", "n3-meet", "n4-meet", "n5-meet", "n5-close", "mm"}
STATES = ("blocked", "drafting", "review", "client", "done")


# A237：调研段收成两项后旧地址兼容一个版本（前端 onsiteLegacy.LEGACY_SEGS 跳转），卡片计数算到现场调研
OLD_SEGS = {"n2-back": "n2-run", "n2-verify": "n2-run",
            "p0-contract": "p0-facts", "p0-team": "p0-facts", "p0-kb": "p0-facts",   # issue 2013：立项三页旧地址
            "n3-facts": "n3-report", "n3-slides": "n3-report", "n4-slides": "n4-plan"}   # issue 2024：并成页内页签的旧子项


def deliv_seg(code: str) -> str:
    return next((s for s, cs in STEP_DELIV.items() if code in cs), "docs")


def deliv_to(code: str) -> str:
    """交付件工作台相对项目根的地址，与前端 navTree.delivSeg 一致：报告自带工作台页签，事实清单在中期材料的事实清单页签。"""
    if code == "D4":
        return "n3-report?tab=wb"
    if code == "D3":
        return "n3-report?part=facts&d=D3"
    return f"{deliv_seg(code)}?d={code}"


def seg_of_link(link: str, code: str) -> str:
    """任务卡链接落到哪个子项；交付件链接（docs?d= / 旧 deliverables/Dx）按交付件归属；不在工序里的返回空。"""
    u = urlsplit(link or "")
    parts = u.path.strip("/").split("/")
    if len(parts) < 3 or parts[0] != "project" or parts[1] != code:
        return ""
    seg = OLD_SEGS.get(parts[2], parts[2])
    if seg == "deliverables" and len(parts) > 3:
        return deliv_seg(parts[3])
    if seg == "docs" and (d := parse_qs(u.query).get("d")):
        return deliv_seg(d[0])
    return seg


def mine_counts(db: Session, user: User, code: str) -> tuple[dict[str, int], int]:
    """本人在本项目可处理的卡（与 /api/my-tasks、前端 byProject 同口径）按子项计数，另给本项目合计。"""
    tasks = [t for t in my_tasks.summary(db, user)["tasks"] if not t.blocked and t.project_code == code]
    out: dict[str, int] = {}
    for t in tasks:
        if s := seg_of_link(t.link, code):
            out[s] = out.get(s, 0) + 1
    return out, len(tasks)


def _client(db: Session, p: Project) -> dict[str, int]:
    """等客户回的件按子项计数（复用 pm_line.chase 的催收清单与会后回流）。"""
    out: dict[str, int] = {}
    kind_of = {r["name"]: r.get("meeting_kind", "") for r in meeting_returns.pending(db, p)}
    for it in pm_line.chase(db, p)["items"]:
        if it.get("code"):
            seg = deliv_seg(it["code"])
        elif it["source"] == "会后回流":
            seg = meetings.page(kind_of.get(it["what"], ""))
        elif it["source"] in ("授权台账", "关口 1"):
            seg = "n1-meet"
        else:
            seg = "n2-run"
        out[seg] = out.get(seg, 0) + 1
    return out


def _written(d: Deliverable) -> datetime | None:
    ts = [aware(s.updated_at) for s in d.sections if s.current_version > 0 and s.updated_at]
    return max(ts) if ts else None


def _stale(delivs: dict[str, Deliverable]) -> dict[str, list[dict]]:
    """需更新（读时算）：已标“需更新”的章，加上上游在本稿最后写入之后又改过的。"""
    out: dict[str, list[dict]] = {}
    for code, d in delivs.items():
        seg = deliv_seg(code)
        for s in d.sections:
            if s.stale_reason and s.current_version > 0:
                out.setdefault(seg, []).append({"what": f"《{d.title}》第 {s.seq} 章需更新", "why": s.stale_reason,
                                                "to": deliv_to(code)})
        w = _written(d)
        for up in freeze.UPSTREAM.get(code, ()):
            u = delivs.get(up)
            if w and u is not None and u.updated_at and aware(u.updated_at) > w:
                out.setdefault(seg, []).append({"what": f"上游《{u.title}》在本稿之后有改动", "why": "上游已变",
                                                "to": deliv_to(up)})
    return out


def _due(db: Session, p: Project, nodes: list) -> dict[str, str]:
    """节点截止日：主计划里程碑预计日（会名认节点，认不出按阶段）。"""
    node_of = {seg: nid for nid, _, kids in nodes for seg, _ in kids}
    out: dict[str, str] = {}
    for m in pm_line.plan(db, p)["milestones"]:
        d = m.get("predicted") or m.get("planned")
        nid = node_of.get(pm_line.meeting_page(pm_line.meeting_name(m.get("what", "")), m.get("stage", "")))
        if d and nid and nid not in out:
            out[nid] = d
    return out


def _state(gate: int, phase: int, ds: list[Deliverable], client: int, mine: int, held: bool) -> str:
    if ds:
        if all(d.status == "signed" for d in ds):
            st = "client" if client else "done"
        elif any(d.status == "review" for d in ds):
            st = "review"
        elif any(d.status == "drafting" for d in ds):
            st = "drafting"
        else:   # 都没开始：阶段未到 → 等前置；当前阶段 → Agent 起草；阶段已过还没写 → 轮到人
            st = "blocked" if phase < gate else "drafting" if phase == gate else "review"
    elif phase > gate or held:
        st = "client" if client else "done"
    elif phase == gate:
        st = "client" if client else "review"
    else:
        st = "blocked"
    return "review" if mine and st != "review" else st


def build(db: Session, p: Project, user: User) -> dict:
    dep = depth.get(db, p)
    nodes = NODES.get(dep, STD)
    drops = customizations.dropped(db, p)
    delivs = {d.code: d for d in p.deliverables if d.code not in drops}
    mine, total = mine_counts(db, user, p.code)
    client = _client(db, p)
    stale = _stale(delivs)
    if (o := scope_ripple.resign_due(db, p)) is not None:
        stale.setdefault(scope_ripple.RESIGN_SEG, []).append(
            {"what": "范围与计划确认单待补签", "why": scope_ripple.resign_text(o), "to": scope_ripple.RESIGN_SEG})
    ao, auths = scope_ripple.auth_resign(db, p)                      # #2385：授权与告知书一并补签
    if ao is not None:
        stale.setdefault(scope_ripple.RESIGN_SEG, []).append(
            {"what": f"{scope_ripple.AUTH_DOC}待补签", "why": f"{scope_ripple.resign_text(ao)}：{'、'.join(auths)}",
             "to": scope_ripple.RESIGN_SEG})
    today = clock.today().isoformat()
    due = _due(db, p, nodes)
    held = {m.kind for m in meetings.list_meetings(db, p) if m.status != "open"}
    out_nodes, prev = [], None
    for nid, name, kids in nodes:
        gate = GATE[nid]
        steps = []
        for seg, label in kids:
            ds = [delivs[c] for c in STEP_DELIV.get(seg, ()) if c in delivs]
            st = _state(gate, p.phase, ds, client.get(seg, 0), mine.get(seg, 0), MEET_KIND.get(seg) in held)
            need = []
            if st == "blocked" and prev:
                need = [{"label": f"{prev['name']} · {s['label']}", "to": s["seg"]}
                        for s in prev["steps"] if s["state"] != "done"] or [{"label": f"{prev['name']}放行", "to": prev["steps"][-1]["seg"]}]
            steps.append({"seg": seg, "label": label, "state": st, "stale": stale.get(seg, []), "due": due.get(nid),
                          "missing": need, "mine": mine.get(seg, 0), "client": client.get(seg, 0),
                          "owner": "项目经理" if seg in PM_SEGS else "顾问"})
        d = due.get(nid)
        node = {"id": nid, "name": name, "due": d, "mine": sum(s["mine"] for s in steps), "steps": steps,
                "overdue": bool(d and d < today and any(s["state"] != "done" for s in steps))}
        out_nodes.append(node)
        prev = node
    return {"depth": dep, "today": today, "nodes": out_nodes, "mine_total": total}
