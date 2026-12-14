"""四期 F4②：改稿与驳回特征（迁移 0054），给 F4③ 触发引擎提供信号；本模块只写特征、汇总，不触发任何动作。

三路信号：
- revision 改稿：改稿差异挖掘（revision_mining.mine）跑完时，每章每类差异（delete / rewrite / add）一行；
  同一交付件重挖按 deliverable_id + source 先删后写，幂等。
- review_waiver 评审驳回：项目经理驳回一条评审阻断问题（quality.waive）时写一行（kind=waiver），
  章节键取问题“位置”指向的章节（指不出章节记交付件代号）。
- practice_reject 做法确认驳回：知识区 kb_practice_decisions 的 reject，只读汇总（分库，不跨库写、不 JOIN），
  按投料来源项目（kb_uploads.source_project）归到项目，在汇总里与主库特征合并。
- rework 在线改稿（四期 A35②，第七节 6）：顾问手改一章后识别改动意图（rework.detect）时写一行，
  kind 为 fact / tone / wording，同一章同一次改动（前后正文摘录哈希相同）只写一次；汇总另给按月修改次数（by_month）看趋势。
- comment 意见处理（五期 A22）：写稿页逐条处理评审意见、专家驳回、客户批注时写一行，
  kind 为 来源_adopt / 来源_decline（review / expert / client），章节键指不出章记交付件代号。

边界：
- 不存正文和标题：只存章节键（交付件代号.章节序号）、计数、改动幅度均值和摘录哈希（audit.digest，16 位）。
- 开关沿用 settings.f4_revision_mining（生产不开）；严格保护、客户不同意回流的项目不写。
- 审计只记计数（mine 的审计里记 features 行数）。

五期 C17 改稿蒸馏规则：从上面特征归纳的规则写在 products/revision_rules/<产品>.yaml（开发线 2 起草，标“待专家认可”），
专家认可后 status 改“已认可”才进起草提示（prompt_hint）；规则文本不含项目数据，不受 F4 开关影响。
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.yamlx import yaml_load

from ..core.audit import digest
from ..kb.controls import FORBIDDEN
from ..models import (
    Deliverable,
    KbPracticeDecision,
    KbUpload,
    KbVersion,
    Project,
    RevisionFeature,
)
from ..products import config
from ..services import guard
from . import review_issues
from .revision_mining import Change, enabled

SOURCES = ("revision", "review_waiver", "practice_reject", "rework", "comment")
INTENT_KIND = {"事实": "fact", "口径": "tone", "措辞": "wording"}
TREND_SOURCES = ("revision", "rework")


def _eligible(project: Project) -> bool:
    return enabled() and project.tier != "strict" and bool(project.flowback_allowed)


def _hash(parts: Iterable[str], code: str) -> str:
    text = "\n".join(parts)
    return digest(text.replace(code, "【客户】") if code else text)


def record_revision(db: Session, project: Project, d: Deliverable,
                    sections: list[tuple[str, list[Change]]]) -> int:
    """写改稿特征（先删本交付件旧的改稿特征再写）。sections：[(章节键, 差异列表)]。返回写入行数。不提交。"""
    db.execute(delete(RevisionFeature).where(RevisionFeature.deliverable_id == d.id,
                                             RevisionFeature.source == "revision"))
    n = 0
    for key, changes in sections:
        by_kind: dict[str, list[Change]] = defaultdict(list)
        for c in changes:
            by_kind[c.kind].append(c)
        for kind, group in sorted(by_kind.items()):
            ratios = [round(1 - c.ratio, 4) if kind == "rewrite" else 1.0 for c in group]
            db.add(RevisionFeature(project_id=project.id, deliverable_id=d.id, section_key=key, source="revision",
                                   kind=kind, count=len(group), change_ratio=round(sum(ratios) / len(ratios), 4),
                                   text_hash=_hash((c.before + "\n" + c.after for c in group), project.code)))
            n += 1
    db.flush()
    return n


def record_waiver(db: Session, project: Project, d: Deliverable, issue: dict) -> bool:
    """项目经理驳回一条评审阻断问题时写一行评审驳回特征。开关关、严格保护、不同意回流时不写。不提交。"""
    if not _eligible(project):
        return False
    titles = {str(s.seq): s.title for s in d.sections}
    secs = sorted(review_issues.sections_of(issue.get("location", ""), titles), key=int)
    key = f"{d.code}.{secs[0]}" if secs else d.code
    db.add(RevisionFeature(project_id=project.id, deliverable_id=d.id, section_key=key, source="review_waiver",
                           kind="waiver", count=1, change_ratio=0.0,
                           text_hash=_hash((issue.get("dimension", ""), issue.get("problem", "")), project.code)))
    db.flush()
    return True


def record_rework(db: Session, project: Project, d: Deliverable, seq: int, intent: str,
                  before: str, after: str, ratio: float) -> bool:
    """在线改稿一次人工修改写一行特征（同一改动不重复写）。开关关、严格保护、不同意回流时不写。不提交。"""
    if not _eligible(project) or intent not in INTENT_KIND:
        return False
    key, h = f"{d.code}.{seq}", _hash((before, after), project.code)
    if db.scalar(select(RevisionFeature.id).where(RevisionFeature.deliverable_id == d.id,
                                                  RevisionFeature.source == "rework",
                                                  RevisionFeature.section_key == key, RevisionFeature.text_hash == h)):
        return False
    db.add(RevisionFeature(project_id=project.id, deliverable_id=d.id, section_key=key, source="rework",
                           kind=INTENT_KIND[intent], count=1, change_ratio=round(ratio, 4), text_hash=h))
    db.flush()
    return True


def record_comment(db: Session, project: Project, d: Deliverable, seq: int | None, source: str, decision: str,
                   text: str) -> bool:
    """写稿页处理一条意见（采纳 / 不采纳）写一行特征。开关关、严格保护、不同意回流时不写。不提交。"""
    if not _eligible(project):
        return False
    db.add(RevisionFeature(project_id=project.id, deliverable_id=d.id,
                           section_key=f"{d.code}.{seq}" if seq is not None else d.code, source="comment",
                           kind=f"{source}_{decision}"[:16], count=1, change_ratio=0.0,
                           text_hash=_hash((text,), project.code)))
    db.flush()
    return True


HINT_MIN = 3
HINT_TEXT = {"fact": "数字、日期、来源常被改正：每个数字和日期都要有证据编号，拿不准的注明 [推断]",
             "tone": "称呼、视角或详略常被改：按定制项和项目卡的称呼与篇幅写",
             "wording": "措辞常被润色：句子写短、先结论后依据"}


RULE_STATUSES = ("待专家认可", "已认可", "不采纳")
RULE_SIGNALS = ("fact", "tone", "wording", "delete", "rewrite", "add", "waiver")
RULES_DIR = "revision_rules"


def load_rules(product: str, base: Path | None = None) -> list[dict]:
    """读 products/revision_rules/<产品小写>.yaml 的 rules 列表；文件不存在返回空列表。"""
    f = (base or config.catalog_dir()) / "products" / RULES_DIR / f"{product.lower()}.yaml"
    if not f.is_file():
        return []
    return list((yaml_load(f.read_text(encoding="utf-8")) or {}).get("rules") or [])


def validate_rules(base: Path | None = None) -> list[str]:
    """校验全部规则文件，返回问题清单（空 = 通过）：编号唯一且带产品前缀、交付件存在、类别与状态合法、
    文字不含机密级内容和资质结论用语。"""
    base = base or config.catalog_dir()
    products = config.load(base).products
    out: list[str] = []
    for f in sorted((base / "products" / RULES_DIR).glob("*.yaml")):
        code = f.stem.upper()
        if code not in products:
            out.append(f"{f.name}：没有产品 {code}")
            continue
        dcodes = {d.code for d in products[code].deliverables} | {"*"}
        seen: set[str] = set()
        for r in load_rules(code, base):
            rid = str(r.get("id", ""))
            where = f"{f.name} {rid}"
            if not rid.startswith(f"{code}-R"):
                out.append(f"{where}：编号应以 {code}-R 前缀开头")
            if rid in seen:
                out.append(f"{where}：编号重复")
            seen.add(rid)
            if r.get("deliverable") not in dcodes:
                out.append(f"{where}：交付件 {r.get('deliverable')} 不在 {code} 产品里")
            if r.get("signal") not in RULE_SIGNALS:
                out.append(f"{where}：signal {r.get('signal')} 应为 {'/'.join(RULE_SIGNALS)} 之一")
            if r.get("status") not in RULE_STATUSES:
                out.append(f"{where}：status {r.get('status')} 应为 {'/'.join(RULE_STATUSES)} 之一")
            text = f"{r.get('rule', '')}\n{r.get('basis', '')}"
            if not str(r.get("rule", "")).strip():
                out.append(f"{where}：rule 为空")
            if hit := [t for t in FORBIDDEN if t in text]:
                out.append(f"{where}：含资质结论用语（{'、'.join(hit)}）")
            if guard.check(text).blocked:
                out.append(f"{where}：含机密级内容")
    return out


def _approved(product: str | None, dcode: str) -> list[str]:
    if not product:
        return []
    return [str(r["rule"]) for r in load_rules(product)
            if r.get("status") == "已认可" and r.get("deliverable") in (dcode, "*")]


def prompt_hint(db: Session, dcode: str | None, product: str | None = None) -> str:
    """起草前提示（第七节 6“下次起草减少同类修改”）：
    1. 该交付件在线改稿同类修改累计 ≥3 次的给一句提醒（跨项目只用计数，特征表不存正文；开关关时不给）；
    2. 五期 C17：本产品经专家认可的改稿蒸馏规则（本交付件或 * 通用）。"""
    if not dcode:
        return ""
    tips: list[str] = []
    if enabled():
        q = (select(RevisionFeature.kind, func.sum(RevisionFeature.count))
             .where(RevisionFeature.source == "rework", RevisionFeature.section_key.like(f"{dcode}.%"))
             .group_by(RevisionFeature.kind))
        tips = [HINT_TEXT[k] for k, n in sorted(db.execute(q)) if k in HINT_TEXT and int(n or 0) >= HINT_MIN]
    tips += _approved(product, dcode)
    return ("# 以往改稿提醒（平台按改稿记录统计与专家认可的改稿规则）\n" + "\n".join(f"- {t}" for t in tips)) if tips else ""


def _by_month(db: Session, ids: list[int]) -> list[dict]:
    """按月汇总改稿次数（改稿差异挖掘 + 在线改稿），在 Python 里按月分组以兼容 SQLite / PostgreSQL。"""
    months: dict[str, dict[str, int]] = defaultdict(lambda: dict.fromkeys(TREND_SOURCES, 0))
    q = select(RevisionFeature.created_at, RevisionFeature.source, RevisionFeature.count).where(
        RevisionFeature.project_id.in_(ids), RevisionFeature.source.in_(TREND_SOURCES))
    for at, source, n in db.execute(q):
        months[at.strftime("%Y-%m")][source] += int(n or 0)
    return [{"month": m, **v} for m, v in sorted(months.items())]


def _practice_rejects(db: Session, codes: list[str]) -> int:
    """知识区只读：来源项目在 codes 里的公司做法确认驳回次数（知识区表之间 JOIN，同库）。"""
    if not codes:
        return 0
    return int(db.scalar(select(func.count()).select_from(KbPracticeDecision)
                         .join(KbVersion, KbVersion.id == KbPracticeDecision.version_id)
                         .join(KbUpload, KbUpload.id == KbVersion.upload_id)
                         .where(KbPracticeDecision.decision == "reject", KbUpload.source_project.in_(codes))) or 0)


def summary(db: Session, projects: list[Project]) -> dict:
    """按章节键和来源聚合计数（主库特征 + 知识区驳回在这里合并）。不返回项目代号以外的标识。"""
    by_source = dict.fromkeys(SOURCES, 0)
    rows: list[dict] = []
    ids = [p.id for p in projects]
    if ids:
        q = (select(RevisionFeature.section_key, RevisionFeature.source, func.sum(RevisionFeature.count),
                    func.avg(RevisionFeature.change_ratio))
             .where(RevisionFeature.project_id.in_(ids))
             .group_by(RevisionFeature.section_key, RevisionFeature.source)
             .order_by(RevisionFeature.section_key, RevisionFeature.source))
        for key, source, total, ratio in db.execute(q):
            rows.append({"section_key": key, "source": source, "count": int(total or 0),
                         "change_ratio": round(float(ratio or 0), 4)})
            by_source[source] = by_source.get(source, 0) + int(total or 0)
    rejects = _practice_rejects(db, [p.code for p in projects])
    if rejects:
        rows.append({"section_key": "", "source": "practice_reject", "count": rejects, "change_ratio": 0.0})
        by_source["practice_reject"] = rejects
    return {"by_source": by_source, "by_section": rows, "total": sum(by_source.values()),
            "by_month": _by_month(db, ids) if ids else []}
