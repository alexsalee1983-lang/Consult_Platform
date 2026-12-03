"""冻结点与影响卡（五期 A66，docs/交付链人机分工与页面.md 第七节 4）。不建表、不迁移。

1. 冻结点：下游可先起草，签署前须上游客户意见已处理（UPSTREAM：D4→D5，D5→D6、D7；A81 补 D1→D2、D3→D4、D4/D5/D7→D8）。
   上游还有未处理的客户批注卡（card_model 类型“客户批注”），或已采纳、还没修订的客户意见（revise.pending_feedback），
   下游提交签署、签署的门禁（quality.gate）不放行。
   A69 起“客户意见已处理”还要有客户确认记录：上游须有一条晚于其最近一次签署的确认记录（client_ack.confirmed）。
2. 影响卡：上游签署时（quality.sign 调 on_signed），上游有章在下游某章写入之后改过，就给下游发一张“影响卡”
   （平台卡，subject = “上游>下游”，同对象未处理的不重发），列出下游受影响的章：
   A 刷新（推荐）→ 受影响章标“需更新”（loops.on_upstream_change，改写后清空）；B 保持 → 须写理由（A65），不标。
   比较起点取“下游该章写入时间”与“同一对上次影响卡处理时间”的较晚者，保持之后上游没再改就不重发。
   影响卡未处理时下游门禁不放行（card_model.GATE_KINDS 含影响卡）。
3. 五期 A68：D6 文件清单是 D7 的措施行。清单增减生效（multifile.on_card_resolved）时 D7 已有正文的，给 D7 发影响卡
   （subject = FILES_SUBJECT，只写文件编号），A 刷新 → D7 已写的章标“需更新”；B 保持须写理由。D7 仍只以 D5 为冻结点上游。
卡片只写交付件编号和章号，不写章名与正文；审计沿用 platform_card / on_upstream_change，不记原文。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Confirmation, Deliverable, Project, User
from . import card_model, deliverables, loops

IMPACT = "影响卡"
# 五期 A81（审计第三节第 6 条）：补 D1→D2、D3→D4、D4/D5/D7→D8，冻结点与影响卡同一套机制
UPSTREAM: dict[str, tuple[str, ...]] = {"D2": ("D1",), "D4": ("D3",), "D5": ("D4",), "D6": ("D5",), "D7": ("D5",),
                                        "D8": ("D4", "D5", "D7")}
FILES_SUBJECT = "D6清单>D7"            # 五期 A68
REFRESH, KEEP = "刷新受影响的章（标“需更新”，复核改写后再签）", "保持现稿（写明理由）"


def downstream_of(code: str) -> list[str]:
    return sorted(k for k, ups in UPSTREAM.items() if code in ups)


def _aware(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=timezone.utc) if t is not None and t.tzinfo is None else t


def _written_at(s) -> datetime | None:
    v = deliverables.get_version(s) if s.current_version else None
    return _aware(v.created_at) if v is not None else None


def _by_code(project: Project, code: str) -> Deliverable | None:
    return next((d for d in project.deliverables if d.code == code), None)


# ---- 1. 冻结点 ----

def reasons(db: Session, d: Deliverable) -> list[str]:
    """下游签署前的冻结点检查与未处理的影响卡；空 = 放行。"""
    from . import client_ack, revise          # revise 依赖 quality，quality.gate 依赖这里：延迟导入
    out: list[str] = []
    project = d.project
    for up in UPSTREAM.get(d.code, ()):
        u = _by_code(project, up)
        if u is None:
            continue
        open_client = db.scalars(select(Confirmation).where(
            Confirmation.project_id == project.id, Confirmation.deliverable_code == up,
            Confirmation.status == "open")).all()
        n = sum(card_model.type_of(c.kind) == card_model.CLIENT for c in open_client)
        n += len(revise.pending_feedback(db, project, u))
        if n:
            out.append(f"上游 {up} 还有 {n} 条客户意见未处理完（含已采纳待修订），处理后才能签署 {d.code}")
        elif client_ack.required(db, project, u) and not client_ack.confirmed(db, project, u):
            out.append(f"上游 {up} 还没有客户确认记录（{up} 签署后登记客户确认邮件或会议纪要），登记后才能签署 {d.code}")
    impact = db.scalar(select(Confirmation.id).where(
        Confirmation.project_id == project.id, Confirmation.kind == IMPACT,
        Confirmation.deliverable_code == d.code, Confirmation.status == "open").limit(1))
    if impact is not None:
        out.append("有上游改动的影响卡未处理：选择刷新或保持后再签署")
    return out


# ---- 2. 影响卡 ----

def _last_kept(db: Session, project: Project, subject: str, exclude: int | None) -> datetime | None:
    t = db.scalar(select(Confirmation.resolved_at).where(
        Confirmation.project_id == project.id, Confirmation.kind == IMPACT, Confirmation.subject == subject,
        Confirmation.status == "resolved", Confirmation.id != (exclude or 0))
        .order_by(Confirmation.resolved_at.desc()).limit(1))
    return _aware(t)


def affected(db: Session, project: Project, up: Deliverable, down: Deliverable,
             exclude: int | None = None) -> tuple[list[int], list[int]]:
    """(下游受影响的章, 上游改过的章)：上游某章写入晚于下游该章写入（及上次影响卡处理，exclude 除外）时间。"""
    since = _last_kept(db, project, f"{up.code}>{down.code}", exclude)
    ups = [(s.seq, t) for s in up.sections if (t := _written_at(s)) is not None]
    hit_down, hit_up = [], set()
    for s in down.sections:
        t = _written_at(s)
        if t is None:
            continue
        base = max(t, since) if since else t
        changed = [seq for seq, ut in ups if ut > base]
        if changed:
            hit_down.append(s.seq)
            hit_up.update(changed)
    return hit_down, sorted(hit_up)


def _seqs(seqs: list[int]) -> str:
    return "、".join(map(str, seqs))


def on_signed(db: Session, project: Project, up: Deliverable) -> int:
    """上游签署后给受影响的下游发影响卡；返回新发的卡数。不提交，由调用方提交。"""
    n = 0
    for code in downstream_of(up.code):
        down = _by_code(project, code)
        if down is None:
            continue
        hit_down, hit_up = affected(db, project, up, down)
        if not hit_down:
            continue
        _, created = loops.platform_card(
            db, project, IMPACT, f"{up.code}>{down.code}",
            f"{up.code} 签署版改动影响 {down.code} 第 {_seqs(hit_down)} 章", [REFRESH, KEEP], "A",
            f"{up.code} 第 {_seqs(hit_up)} 章在 {down.code} 这些章写入之后改过；{down.code} 依据 {up.code} 起草，建议刷新",
            f"选 A：{down.code} 受影响的章标“需更新”，复核改写后才能签署；选 B：保持现稿，须写理由",
            "platform", deliverable=down.code)
        n += created
    return n


def on_files_changed(db: Session, project: Project, file_key: str) -> int:
    """五期 A68：D6 文件清单增减生效，D7 已有正文时发影响卡（同对象未处理的不重发）；返回新发的卡数。不提交。"""
    down = _by_code(project, "D7")
    if down is None or not any(s.current_version for s in down.sections):
        return 0
    _, created = loops.platform_card(
        db, project, IMPACT, FILES_SUBJECT, "D6 文件清单变更影响 D7 措施行", [REFRESH, KEEP], "A",
        f"D6 文件清单增减了 {file_key[:32]}；D7 措施行按 D6 文件清单排，建议刷新",
        "选 A：D7 已写的章标“需更新”，复核改写后才能签署；选 B：保持现稿，须写理由",
        "platform", deliverable="D7")
    return int(created)


def on_card_resolved(db: Session, user: User, c: Confirmation) -> int:
    """影响卡选 A：按处理时的情况重算受影响章并标“需更新”（同一套 on_upstream_change）。"""
    if c.kind != IMPACT or c.agent_code or c.choice != "A":
        return 0
    project = c.project
    if c.subject == FILES_SUBJECT:
        marked = loops.on_upstream_change(db, project, "D6 文件清单变更", [("D7", None)])
        db.commit()
        return marked
    up_code, _, down_code = (c.subject or "").partition(">")
    up, down = _by_code(project, up_code), _by_code(project, down_code)
    if up is None or down is None:
        return 0
    hit_down, _ = affected(db, project, up, down, exclude=c.id)   # 重算时不把本卡当成“上次处理”
    marked = loops.on_upstream_change(db, project, f"上游 {up_code} 改动", [(down_code, seq) for seq in hit_down])
    db.commit()
    return marked
