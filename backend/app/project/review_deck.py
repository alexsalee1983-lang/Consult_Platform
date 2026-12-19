"""评审 PPT 工作台（六期 A246，总成 v3.5 5.14.2 与“动作表 · 方案材料”，演示 v10 方案材料 › 评审 PPT）。

- 幻灯由程序从三份前置汇总：取舍决策卡（关键方向取舍、待您决定的取舍点）、目标方案（第 1 章要点）、
  整改建议路线图（短 / 中 / 长期、甘特、项目包）；每页带来源。导出 PPT（plan_d5d7.review_pptx）与工作台读同一份
  slides()，改过的字一并进导出（唯一数据源，总成 2.12）。
- 前三份未就绪：status=wait，列缺哪份，不出幻灯；就绪即出草稿（status=draft，现算，不另落库）。
- 审阅级“审”；版式锁定公司母版（EXPORT_TEMPLATE_PPTX），平台只改文字，不改版式。
- 人改：标题、要点、演讲备注改一页记一个新版本（乐观锁 version），过机密级检测与对外硬规则；右栏批注。
  改过的页记改时上游内容摘要 base_sha，上游再变即“需更新”：用上游（丢掉改字，批注保留）或忽略（保留改字）。
审计只记页键、页号、版本、长度，不记正文与批注原文。只写差距分析、符合性初判、整改建议。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.db import utcnow
from ..models import Project, ReviewSlide, User
from ..services import guard
from . import d4_midterm, outward, tradeoffs
from . import deliverables as dsvc

LEVEL = "审"
MAX_POINTS, MAX_POINT, MAX_NOTES, MAX_COMMENT, MAX_COMMENTS = 20, 200, 1000, 300, 50
SRC_TRADEOFF = {"label": "取舍决策卡", "dcode": "", "tab": "tradeoff"}


class DeckError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _src(label: str, dcode: str, tab: str) -> dict[str, str]:
    return {"label": label, "dcode": dcode, "tab": tab}


def _slide(key: str, title: str, points: list[str], src: list[dict], table: list[list[str]] | None = None) -> dict:
    return {"key": key, "title": title, "points": points, "table": table, "src": src}


def upstream(db: Session, project: Project) -> tuple[list[dict], list[dict], str]:
    """（前三份就绪情况、程序现算的幻灯、目标方案第 1 章正文）。幻灯不论就绪与否都算，导出沿用 A115 的宽松口径。"""
    from . import plan_d5d7 as pd
    d5 = pd._deliverable(project, "D5")
    sec = next((s for s in d5.sections if s.seq == 1), None) if d5 is not None else None
    v = dsvc.get_version(sec) if sec is not None else None
    summary = v.body.strip() if v is not None and v.body.strip() else ""
    rm = pd.roadmap(db, project)
    bars = rm["bars"]
    dirs = tradeoffs.directions(db, project)
    ready = [{"key": "tradeoff", "name": "取舍决策卡", "ok": bool(dirs)},
             {"key": "target", "name": "目标方案", "ok": bool(summary)},
             {"key": "roadmap", "name": "整改建议路线图", "ok": bool(bars)}]
    d5s, d7s = _src("目标方案 · 第 1 章", "D5", "target"), _src("整改建议路线图", "D7", "roadmap")
    slides = [_slide("target", "目标方案要点",
                     [x.strip() for x in summary.splitlines() if x.strip()] or ["（D5 第 1 章还没有正文）"], [d5s]),
              _slide("phases", "实施路线图（短 / 中 / 长期）",
                     [f"{p['name']}（第 {p['start']}～{p['end']} 月）：{p['count']} 项" for p in rm["phases"]], [d7s])]
    if bars:
        slides.append(_slide("gantt", "实施路线图（甘特，按季度）", [], [d7s], pd._gantt(bars, rm["horizon"])))
    pack = ([["编号", "措施", "优先级", "责任部门", "周期", "验收标准", "追溯 D4 发现"]]
            + [[b["id"], b["title"], *[b[k] if label not in b["missing"] else "缺" for k, label in pd.ELEMENTS],
                "、".join(b["trace"]) or "—"] for b in bars]
            if bars else [["编号", "说明"], ["—", "D7 路线图还没有结构化措施"]])
    slides.append(_slide("pack", "项目包（四要素与追溯 D4 发现）", [], [d7s], pack))
    decided = [tradeoffs.direction_line(d) for d in dirs if d["state"] != "pending"]
    if decided:
        slides.append(_slide("decided", "关键方向取舍", decided, [SRC_TRADEOFF]))
    pending = tradeoffs.review_points(dirs)
    if pending:                                               # A129：未定方向请客户在评审会上定
        slides.append(_slide("points", "待您决定的取舍点",
                             [f"方向 {x['no']} · {x['title']}：候选 {' / '.join(x['candidates'])}" for x in pending],
                             [SRC_TRADEOFF]))
    asks = [f"{i + 1}. {t}" for i, t in enumerate(pd.REVIEW_POINTS)]
    if rm["uncovered"]:
        asks.append(f"尚无措施覆盖的发现：{'、'.join(rm['uncovered'][:30])}")
    asks.append(d4_midterm.DISCLAIMER)
    slides.append(_slide("ask", "请您评审", asks, []))
    return ready, slides, summary


def _sha(s: dict) -> str:
    raw = json.dumps([s["title"], s["points"], s["table"]], ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _rows(db: Session, project: Project) -> dict[str, ReviewSlide]:
    return {r.slide_key: r for r in db.scalars(select(ReviewSlide).where(ReviewSlide.project_id == project.id))}


def slides(db: Session, project: Project) -> tuple[list[dict], list[dict], str]:
    """上游幻灯叠加人工改字与批注：（就绪情况、幻灯、目标方案第 1 章正文）。导出与工作台都读这里。"""
    ready, base, summary = upstream(db, project)
    rows = _rows(db, project)
    out = []
    for no, s in enumerate(base, 1):
        r = rows.get(s["key"])
        edited = r is not None and r.edited
        cur = {**s, "no": no, "notes": "", "version": r.version if r else 0, "edited": edited, "stale": False,
               "comments": list(r.comments or []) if r else [], "upstream": None}
        if r is not None and edited:
            cur.update(title=r.title, points=list(r.points or []), notes=r.notes, stale=r.base_sha != _sha(s),
                       upstream={"title": s["title"], "points": s["points"]})
        out.append(cur)
    return ready, out, summary


def view(db: Session, project: Project) -> dict[str, Any]:
    ready, ss, _ = slides(db, project)
    ok = all(x["ok"] for x in ready)
    master = "公司母版" if (get_settings().export_template_pptx or "").strip() else "平台内置版式（未配置公司母版）"
    return {"status": "draft" if ok else "wait", "ready": ready, "slides": ss if ok else [], "level": LEVEL,
            "master": master, "stale": sum(s["stale"] for s in ss) if ok else 0}


def _blocked(db: Session, user: User, project: Project, action: str, text: str, **extra: Any) -> None:
    hits = outward.check(text) if text else []
    if text and guard.check(text).blocked:
        hits = ["机密级"]
    if hits:
        audit.record(db, actor=user.username, action=action, result="blocked", project_code=project.code,
                     reason="guard", categories=hits, **extra)
        db.commit()
        raise DeckError(422, f"文字命中{'、'.join(hits)}检测，没有保存（勿填口令、密钥、IP 规划、个人信息样本，"
                             "不写测评或认证结论）")


def _target(db: Session, project: Project, key: str) -> tuple[dict, dict, ReviewSlide]:
    ready, base, _ = upstream(db, project)
    if not all(x["ok"] for x in ready):
        raise DeckError(409, "前三份（取舍决策卡、目标方案、路线图）还没就绪，评审 PPT 草稿未出")
    s = next((x for x in base if x["key"] == key), None)
    if s is None:
        raise DeckError(404, "没有这一页")
    r = _rows(db, project).get(key)
    if r is None:
        r = ReviewSlide(project_id=project.id, slide_key=key, points=[], comments=[], version=0, edited=False,
                        title="", notes="", base_sha="", edited_by="")
        db.add(r)
    no = next(i for i, x in enumerate(base, 1) if x["key"] == key)
    return s, {"slide": key, "page": no}, r


def edit(db: Session, user: User, project: Project, key: str, title: str, points: list[str], notes: str,
         version: int) -> dict:
    s, ref, r = _target(db, project, key)
    title = " ".join((title or "").split())[:100]
    points = [" ".join(p.split())[:MAX_POINT] for p in points if p and p.strip()][:MAX_POINTS]
    notes = (notes or "").strip()[:MAX_NOTES]
    if not title:
        raise DeckError(422, "标题不能为空")
    if s["table"] is None and not points:
        raise DeckError(422, "要点至少一条")
    if version != r.version:
        raise DeckError(409, "这一页已被别人改过，刷新后再改")
    text = "\n".join([title, *points, notes])
    _blocked(db, user, project, "plan.review_slide_edit", text, **ref)
    r.edited, r.title, r.points, r.notes = True, title, points, notes
    r.version, r.base_sha, r.edited_by, r.updated_at = r.version + 1, _sha(s), user.username, utcnow()
    audit.record(db, actor=user.username, action="plan.review_slide_edit", result="allowed",
                 project_code=project.code, version=r.version, size=len(text), **ref)
    db.commit()
    return view(db, project)


def comment(db: Session, user: User, project: Project, key: str, text: str) -> dict:
    _, ref, r = _target(db, project, key)
    text = " ".join((text or "").split())[:MAX_COMMENT]
    if not text:
        raise DeckError(422, "批注不能为空")
    if len(r.comments or []) >= MAX_COMMENTS:
        raise DeckError(409, f"这一页批注已满 {MAX_COMMENTS} 条")
    _blocked(db, user, project, "plan.review_slide_comment", text, **ref)
    r.comments = [*(r.comments or []), {"who": user.display_name or user.username, "text": text,
                                        "at": utcnow().isoformat(timespec="minutes")}]
    audit.record(db, actor=user.username, action="plan.review_slide_comment", result="allowed",
                 project_code=project.code, size=len(text), **ref)
    db.commit()
    return view(db, project)


def resolve_stale(db: Session, user: User, project: Project, key: str, action: str) -> dict:
    s, ref, r = _target(db, project, key)
    if action not in ("use_source", "ignore"):
        raise DeckError(422, "只能选“用上游”或“忽略”")
    if not r.edited:
        raise DeckError(409, "这一页没有改过，不需要处理")
    if action == "ignore":
        r.base_sha = _sha(s)
    else:
        r.edited, r.title, r.points, r.notes, r.base_sha, r.version = False, "", [], "", "", r.version + 1
    r.edited_by, r.updated_at = user.username, utcnow()
    audit.record(db, actor=user.username, action="plan.review_slide_stale", result="allowed",
                 project_code=project.code, choice=action, version=r.version, **ref)
    db.commit()
    return view(db, project)


def delete_for_project(db: Session, project_id: int) -> int:
    return db.execute(delete(ReviewSlide).where(ReviewSlide.project_id == project_id)).rowcount or 0
