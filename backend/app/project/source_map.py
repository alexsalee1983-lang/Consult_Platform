"""六期 A230（issue 1529）：信息源地图与五条同步规则（总成 v3.2 5.5、《调研与数据同步优化方案》第二节 S1～S5）。

- 信息源地图：13 类主数据各一个源头、谁跟着变、怎么传，清单在 products/facts/sources.yaml。
- 客户部门与接口人的唯一源头是项目全景 › 干系人（字段 stakeholders.departments，一行一个“部门｜接口人”）；
  调研准备矩阵的列、日程、问卷从这里读（启动会回流 C 类“各条线接口人”确认后直接落这里，见 from_kickoff）。
- 改前看影响（S3）：fact_impact / department_impact 只读不落库；改后三种传法（S4）：
  cascade 级联（结构性数据直接改）/ stale 需更新（文本段落标记）/ notify 只提示（只告诉你有几处，人去处理）。
  预览与执行用同一组选择器，计数一致。
- 停用不删除（S5）：停用部门 = 在干系人那一行加“已退出调研（日期）”，写一条全景修订；
  日程里该部门的场次取消（日程修订号 +1，已发 / 已确认回到草稿重发）、未导入的问卷作废（superseded），
  访谈提纲随场次移除，正文里提到该部门的段落标“需更新”；已收的答案、修订记录保留。
审计只记字段键、计数、长度与哈希，不记部门名与值原文（红线 4）。
"""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.db import utcnow
from ..core.errors import ServiceError
from ..core.yamlx import yaml_load
from ..models import (Deliverable, DeliverableSection, InterviewSchedule, Project, SectionVersion, User)
from ..models.survey import SelfEvalPack, SurveyAnswer
from ..products.config import catalog_dir
from . import facts
from .export import TZ

DEPT_KEY = "stakeholders.departments"
RETIRED = "已退出调研"
MODES = {"cascade": "级联", "stale": "需更新", "notify": "只提示", "keep": "保留"}
OPEN_PACKS = ("issued", "sent")
STALE_REASON = "项目全景改了"
_SPLIT = re.compile(r"[｜|]")
_ROLE_SPLIT = re.compile(r"[\s/／、,，;；｜|·()（）]+")
_KICK_SPLIT = re.compile(r"[\n；;]+")
_KICK_PAIR = re.compile(r"[：:｜|]")


class SourceMapError(ServiceError):
    pass


def _path() -> Path:
    return catalog_dir() / "products" / "facts" / "sources.yaml"


@lru_cache(maxsize=4)
def _load(path: str, mtime: float) -> dict[str, Any]:
    data = yaml_load(Path(path).read_text(encoding="utf-8")) or {}
    classes = [{"name": str(c["name"]), "source": str(c["source"]), "edit_at": str(c.get("edit_at") or ""),
                "downstream": str(c["downstream"]), "modes": [str(m) for m in c.get("modes") or []],
                "mode_names": [MODES.get(str(m), str(m)) for m in c.get("modes") or []],
                "note": str(c.get("note") or ""), "fact_keys": [str(k) for k in c.get("fact_keys") or []]}
               for c in data.get("classes") or []]
    for c in classes:
        if not set(c["modes"]) <= {"cascade", "stale", "notify"}:
            raise ValueError(f"信息源地图 {c['name']} 的传法只能是 cascade / stale / notify")
    return {"rules": [{"name": str(r["name"]), "text": str(r.get("text") or "")} for r in data.get("rules") or []],
            "classes": classes}


def config() -> dict[str, Any]:
    p = _path()
    return _load(str(p), p.stat().st_mtime)


def _hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


# ---- 部门（项目全景 › 干系人） ----

def parse_departments(text: str) -> list[dict[str, Any]]:
    out, seen = [], set()
    for line in (text or "").splitlines():
        parts = [x.strip() for x in _SPLIT.split(line)]
        name = parts[0] if parts else ""
        if not name or name in seen:
            continue
        seen.add(name)
        note = "｜".join(x for x in parts[2:] if x)
        out.append({"name": name, "contact": parts[1] if len(parts) > 1 else "", "active": RETIRED not in note,
                    "note": note})
    return out


def _format(deps: list[dict[str, Any]]) -> str:
    return "\n".join("｜".join(x for x in (d["name"], d["contact"], d["note"]) if x) if d["note"] or d["contact"]
                     else d["name"] for d in deps if d["name"])


def _dept_row(db: Session, project: Project):
    return facts.rows(db, project).get(DEPT_KEY)


def departments(db: Session, project: Project) -> list[dict[str, Any]]:
    row = _dept_row(db, project)
    return parse_departments(row.value if row is not None and row.active else "")


def view(db: Session, project: Project) -> dict[str, Any]:
    row = _dept_row(db, project)
    return {**config(), "modes": MODES, "departments": departments(db, project), "fact_key": DEPT_KEY,
            "revision": row.revision if row is not None else 0}


# ---- 选择器：预览与执行共用 ----

def _schedule(db: Session, project: Project) -> InterviewSchedule | None:
    return db.scalar(select(InterviewSchedule).where(InterviewSchedule.project_id == project.id))


def _strip_longer(text: str, name: str, names: list[str]) -> str:
    """去掉包含本部门名的更长部门名（“内部审计部”之于“审计部”），免得子串误命中。"""
    for other in sorted((n for n in names if n != name and name in n), key=len, reverse=True):
        text = text.replace(other, " ")
    return text


def _names(db: Session, project: Project) -> list[str]:
    return [d["name"] for d in departments(db, project)]


def role_matches(role: str, name: str, names: list[str]) -> bool:
    """角色按分隔符拆词，某个词以部门名开头才算这个部门（“审计部负责人”算，“内部审计部”不算）。"""
    if not name:
        return True
    return any(w.startswith(name) for w in _ROLE_SPLIT.split(_strip_longer(role or "", name, names)))


def _sessions(db: Session, project: Project, name: str = "") -> list[dict]:
    row, names = _schedule(db, project), _names(db, project)
    return [s for s in (row.sessions if row else []) or [] if role_matches(str(s.get("role", "")), name, names)]


def _packs(db: Session, project: Project, name: str = "") -> list[SelfEvalPack]:
    q = select(SelfEvalPack).where(SelfEvalPack.project_id == project.id, SelfEvalPack.status.in_(OPEN_PACKS))
    names = _names(db, project)
    return [p for p in db.scalars(q) if role_matches(p.respondent_role or "", name, names)]


def _answers(db: Session, project: Project, name: str) -> int:
    names = _names(db, project)
    return sum(1 for r in db.scalars(select(SurveyAnswer.respondent_role).where(SurveyAnswer.project_id == project.id))
               if role_matches(r or "", name, names))


def _current_sections(db: Session, project: Project) -> list[tuple[DeliverableSection, SectionVersion]]:
    q = (select(DeliverableSection, SectionVersion).join(Deliverable, Deliverable.id == DeliverableSection.deliverable_id)
         .join(SectionVersion, (SectionVersion.section_id == DeliverableSection.id)
               & (SectionVersion.version == DeliverableSection.current_version))
         .where(Deliverable.project_id == project.id, DeliverableSection.current_version > 0,
                DeliverableSection.stale_reason == ""))
    return [(s, v) for s, v in db.execute(q).all()]


def _sections_for_key(db: Session, project: Project, key: str) -> list[DeliverableSection]:
    out = []
    for s, v in _current_sections(db, project):
        used = (v.sources or {}).get("facts") if isinstance(v.sources, dict) else None
        if isinstance(used, dict) and key in used:
            out.append(s)
    return out


def _body_mentions(body: str, name: str, names: list[str]) -> bool:
    """正文提到部门：去掉更长部门名后仍含部门名，且前面不是“内部”这类修饰（未登记的更长名也不误命中）。"""
    text = _strip_longer(body or "", name, names)
    return any(not text[:m.start()].endswith(("内部", "外部")) for m in re.finditer(re.escape(name), text))


def _sections_for_dept(db: Session, project: Project, name: str) -> list[DeliverableSection]:
    names = _names(db, project)
    return [s for s, v in _current_sections(db, project)
            if _body_mentions(v.body or "", name, names) or DEPT_KEY in (((v.sources or {}).get("facts") or {}) if isinstance(v.sources, dict) else {})]


def _impact(kind: str, label: str, count: int, mode: str, text: str) -> dict[str, Any]:
    return {"kind": kind, "label": label, "count": count, "mode": mode, "mode_name": MODES[mode], "text": text}


def _paragraph_impact(n: int) -> dict[str, Any]:
    return _impact("paragraphs", "交付件段落", n, "stale", "标“需更新”，起草人按新值重写")


def fact_impact(db: Session, project: Project, key: str) -> dict[str, Any]:
    """改全景字段前看影响：引用该字段的段落（保存后标需更新）；干系人、周期字段另列日程、问卷、提纲（只提示）。"""
    f = facts.field_of(project, key)
    if f is None:
        raise SourceMapError(404, "全景里没有这个字段")
    out = [_paragraph_impact(len(_sections_for_key(db, project, key)))]
    if key.startswith("stakeholders.") or key.startswith("schedule."):
        sess = _sessions(db, project)
        out.append(_impact("sessions", "日程场次", len(sess), "notify", "看一下日程是否要调；停用部门请用“停用”"))
        if key.startswith("stakeholders."):
            out.append(_impact("questionnaires", "未回收的问卷", len(_packs(db, project)), "notify", "已发出的问卷不自动改"))
            out.append(_impact("outlines", "访谈提纲", len({s.get("role") for s in sess}), "notify", "提纲按场次角色生成"))
    cls = next((c["name"] for c in config()["classes"] if key in c["fact_keys"]), "")
    return {"key": key, "label": f.label, "class": cls, "impacts": out}


def mark_stale_for_key(db: Session, project: Project, key: str) -> int:
    """保存全景字段后：引用它的段落标“需更新”（由 facts.save 调用，不提交）。"""
    secs = _sections_for_key(db, project, key)
    for s in secs:
        s.stale_reason, s.stale_at = STALE_REASON, utcnow()
    return len(secs)


def _find(db: Session, project: Project, name: str) -> dict[str, Any]:
    d = next((x for x in departments(db, project) if x["name"] == name.strip()), None)
    if d is None:
        raise SourceMapError(404, "干系人里没有这个部门")
    return d


def _dept_impacts(db: Session, project: Project, name: str) -> list[dict[str, Any]]:
    sess = _sessions(db, project, name)
    return [
        _impact("sessions", "日程场次", len(sess), "cascade", "取消；日程出新版，已发客户的回到草稿重发并出通知文本"),
        _impact("questionnaires", "未回收的问卷", len(_packs(db, project, name)), "cascade", "作废；给接口人的作废通知文本进我的任务"),
        _impact("outlines", "访谈提纲", len({s.get("role") for s in sess}), "cascade", "随场次移除"),
        _paragraph_impact(len(_sections_for_dept(db, project, name))),
        _impact("answers", "已收的问卷答案", _answers(db, project, name), "keep", "保留，标“来源部门已退出调研”"),
    ]


def department_impact(db: Session, project: Project, name: str) -> dict[str, Any]:
    d = _find(db, project, name)
    if not d["active"]:
        raise SourceMapError(409, "这个部门已经停用")
    row = _dept_row(db, project)
    return {"name": d["name"], "revision": row.revision if row is not None else 0,
            "impacts": _dept_impacts(db, project, d["name"])}


def retire_department(db: Session, user: User, project: Project, name: str, revision: int | None) -> dict[str, Any]:
    """停用部门 = 改项目全景 › 干系人（停用不删除），下游按影响预览级联或标需更新。"""
    d = _find(db, project, name)
    row = _dept_row(db, project)
    if revision is None or row is None or revision != row.revision:
        raise SourceMapError(409, {"message": "干系人已被别人改过，请刷新后再停用", "revision": row.revision if row else 0})
    if not d["active"]:
        raise SourceMapError(409, "这个部门已经停用")
    name = d["name"]
    impacts = _dept_impacts(db, project, name)
    deps = departments(db, project)
    for x in deps:
        if x["name"] == name:
            today = utcnow().astimezone(TZ).date().isoformat()
            x["note"] = "｜".join(y for y in (x["note"], f"{RETIRED}（{today}）") if y)
    f = facts.field_of(project, DEPT_KEY)
    if f is None:
        raise SourceMapError(422, "本项目的全景没有干系人字段")
    facts._write(db, user, project, f, row, _format(deps), row.status, "consultant", "停用部门")
    sch = _schedule(db, project)
    gone = _sessions(db, project, name)
    if sch is not None and gone:
        sch.sessions = [s for s in sch.sessions or [] if s not in gone]
        sch.rev = (sch.rev or 0) + 1
        sch.updated_by, sch.updated_at = user.username, utcnow()
        if sch.status != "draft":
            sch.status, sch.sent_by, sch.sent_at, sch.confirmed_by, sch.confirmed_at = "draft", "", None, "", None
    for p in _packs(db, project, name):
        p.status = "superseded"
    for s in _sections_for_dept(db, project, name):
        s.stale_reason, s.stale_at = STALE_REASON, utcnow()
    db.flush()
    audit.record(db, actor=user.username, action="facts.department_retire", result="allowed",
                 project_code=project.code, key=DEPT_KEY, name_hash=_hash(name),
                 **{x["kind"]: x["count"] for x in impacts})
    db.commit()
    return {"name": name, "impacts": impacts, "departments": departments(db, project)}


# ---- 启动会回流 ----

def parse_kickoff(text: str) -> list[dict[str, Any]]:
    """“信息科技部：接口人（信息科技部）；审计部：接口人（审计部）” → 部门与接口人。"""
    out = []
    for part in _KICK_SPLIT.split(text or ""):
        bits = [x.strip() for x in _KICK_PAIR.split(part, maxsplit=1)]
        if bits and bits[0]:
            out.append({"name": bits[0][:32], "contact": bits[1][:64] if len(bits) > 1 else "", "active": True, "note": ""})
    return out


def from_kickoff(db: Session, user: User, project: Project, text: str) -> int:
    """启动会回流“各条线接口人”确认后直接落全景干系人：新部门追加，已有部门补空着的接口人；不删、不改已停用的。
    由 meetings.confirm 调用，不提交、不另记审计（会议确认审计已记）。返回新增或补全的部门数。"""
    got = parse_kickoff(text)
    if not got:
        return 0
    deps = departments(db, project)
    by = {d["name"]: d for d in deps}
    n = 0
    for g in got:
        cur = by.get(g["name"])
        if cur is None:
            deps.append(g)
            by[g["name"]] = g
            n += 1
        elif not cur["contact"] and g["contact"] and cur["active"]:
            cur["contact"] = g["contact"]
            n += 1
    if n:
        f = facts.field_of(project, DEPT_KEY)
        if f is not None:
            facts._write(db, user, project, f, _dept_row(db, project), _format(deps), "confirmed", "meeting", "启动会回流")
    return n
