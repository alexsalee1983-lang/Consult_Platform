"""导出前自动检查与对外格式（六期 #1277，54-v4 EXPCHK，总账 #1228 A5）。

只读：导出框打开时调一次，逐项给出 ok（通过）/ warn（提示：可导出，写进修订说明并由项目经理确认）/
block（不能导出）/ na（不适用）。全部复用已有规则，不调模型、不落库、不记审计：
1. 资质用语与机密级：outward.check（与导出接口同一套硬规则），命中即 block；质量事件冻结导出也 block。
2. 严格保护占位符：cards.placeholder_problems（真名、IP、系统名、原话），命中 block；标准保护 na。
3. 去标识（客户版）：正文里残留的内部批注、推断 / 依据待核实标记、项目内部成员姓名 → warn；内部版 na。
4. 引用事实已定稿：正文引用的发现（F-xx）仍是草稿或没有证据编号 → warn（导出前人补证或在修订说明写“待客户补充证据”）。
5. 跨文件一致：consistency.check（D4～D8 与术语表、关键数字表）有出入 → warn。
6. 版本一致：与该件上一次客户版导出（审计 deliverable.export 里的修订号和各章版本）比，算出本次改了哪几章；未签署 → warn（带草稿水印）。
对外格式：封面 · 版本页（所用模板）、术语表（本文用到的项目术语条数）、修订说明（相对上次客户版导出的改动章）。
返回文字只含编号、计数和章节号，不回显正文。
"""
from __future__ import annotations

import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AuditLog, Deliverable, Finding, Project, ProjectMember, User
from ..services import quality_incidents
from . import cards, consistency, outward
from . import deliverables as dsvc

OK, WARN, BLOCK, NA = "ok", "warn", "block", "na"
_INTERNAL_NOTE = re.compile(r"【(?:内部|批注|备注)[^】]*】|（内部[：:][^）]*）|\[(?:推断|模型推断)\]|【依据待核实】")
_FID = re.compile(r"(?<![A-Za-z0-9])F-\d{2,4}(?!\d)")


def _texts(d: Deliverable) -> list[tuple[int, str]]:
    return [(s.seq, v.body if (v := dsvc.get_version(s)) else "") for s in d.sections]


def _item(key: str, name: str, level: str, detail: str) -> dict:
    return {"key": key, "name": name, "level": level, "detail": detail}


def _seqs(nums: list[int]) -> str:
    return "、".join(f"第 {n} 章" for n in nums)


def last_client_export(db: Session, project: Project, d: Deliverable) -> dict | None:
    """该件上一次成功的客户版导出（审计里的修订号、各章版本、时间）；没有返回 None。"""
    logs = db.scalars(select(AuditLog).where(AuditLog.project_code == project.code, AuditLog.action == "deliverable.export",
                                             AuditLog.result == "allowed").order_by(AuditLog.id.desc())).all()
    for x in logs:
        try:
            det = json.loads(x.detail or "{}")
        except ValueError:
            continue
        if det.get("deliverable") == d.code and det.get("edition", "client") == "client":
            return {"revision": det.get("revision"), "versions": det.get("versions") or {}}
    return None


def _member_names(db: Session, project: Project) -> set[str]:
    users = db.scalars(select(User).join(ProjectMember, ProjectMember.user_id == User.id)
                       .where(ProjectMember.project_id == project.id)).all()
    return {n for u in users for n in (u.display_name, u.username) if n and len(n) >= 2}


def precheck(db: Session, project: Project, d: Deliverable, edition: str = "client") -> dict:
    texts = _texts(d)
    full = "\n".join([d.title] + [f"{s.title}\n{t}" for s, (_, t) in zip(d.sections, texts)])
    client = edition == "client"
    items: list[dict] = []

    hits = outward.check(full)
    frozen = quality_incidents.export_frozen(db, project.code, d.code)
    if hits:
        items.append(_item("qualification", "资质用语与机密级", BLOCK, f"命中对外硬规则：{'、'.join(hits)}，改正后再导出"))
    else:
        items.append(_item("qualification", "资质用语与机密级", OK,
                           "未出现测评结论、认证结论用语；统一为差距分析、符合性初判、整改建议；未命中机密级"))
    if frozen is not None:
        items.append(_item("frozen", "质量事件", BLOCK, f"质量事件 #{frozen} 冻结导出，事件复盘关闭后恢复"))

    if project.tier == "strict":
        bad = [seq for seq, t in texts if t and cards.placeholder_problems(t)]
        items.append(_item("placeholder", "严格保护占位符", BLOCK if bad else OK,
                           f"{_seqs(bad)}仍有真名、IP 段、系统名或原话，改为占位符后再导出" if bad
                           else "客户名、系统名、人名、IP 段全部为占位符"))
    else:
        items.append(_item("placeholder", "严格保护占位符", NA, "不适用（标准保护）"))

    if client:
        names = _member_names(db, project)
        notes = [seq for seq, t in texts if _INTERNAL_NOTE.search(t)]
        people = [seq for seq, t in texts if any(n in t for n in names)]
        parts = ([f"{_seqs(notes)}有内部批注或推断 / 依据待核实标记"] if notes else []) + \
                ([f"{_seqs(people)}出现项目内部人员姓名"] if people else [])
        items.append(_item("deid", "去标识（客户版）", WARN if parts else OK,
                           "；".join(parts) if parts else "内部批注、推断标记、内部人员已去除"))
    else:
        items.append(_item("deid", "去标识（客户版）", NA, "内部版不去标识，只在公司内部流转"))

    cited = sorted(set(_FID.findall(full)))
    if not cited:
        items.append(_item("facts", "引用事实已定稿", OK, "本件未引用发现表事实"))
    else:
        found = {f.fid: f for f in db.scalars(select(Finding).where(Finding.project_id == project.id, Finding.fid.in_(cited)))}
        draft = [k for k in cited if k in found and found[k].status == "draft"]
        no_ev = [k for k in cited if k in found and not found[k].evidence_refs]
        parts = ([f"{'、'.join(draft)} 仍是草稿"] if draft else []) + \
                ([f"{'、'.join(no_ev)} 缺证：导出前补证，或在修订说明写“待客户补充证据”"] if no_ev else [])
        items.append(_item("facts", "引用事实已定稿", WARN if parts else OK,
                           "；".join(parts) if parts else f"引用的 {len(cited)} 项发现均已确认且有证据"))

    if d.code in consistency.CHECKED:
        issues = consistency.check(db, project, d)   # 会整表重算术语表（不提交，见文末 rollback）
        items.append(_item("consistency", "跨文件一致", WARN if issues else OK,
                           f"与术语表、关键数字表有 {len(issues)} 处出入（{_seqs(sorted({i.seq for i in issues}))}）"
                           if issues else "与术语表、关键数字表一致"))
    else:
        items.append(_item("consistency", "跨文件一致", NA, "本件不做跨文件比对（只查 D4～D8）"))

    last = last_client_export(db, project, d)
    current = {str(seq): v.version if (v := dsvc.get_version(s)) else 0 for s, (seq, _) in zip(d.sections, texts)}
    if last is None:
        changed: list[int] = []
        ver_detail = f"首次导出客户版 v{d.revision}"
    else:
        changed = sorted(int(k) for k, v in current.items() if last["versions"].get(k) != v)
        ver_detail = (f"导出 v{d.revision} = 客户上次收到 v{last['revision']} + 本次 {len(changed)} 章修订" if changed
                      else f"与客户上次收到的 v{last['revision']} 内容相同")
    if d.status != "signed":
        items.append(_item("version", "版本一致", WARN, f"{ver_detail}；尚未签署，导出带草稿水印"))
    else:
        items.append(_item("version", "版本一致", OK, ver_detail))

    used_terms = sum(1 for t in consistency.table(db, project) if t.kind == "term" and t.name in full)
    db.rollback()                                    # 只读：consistency.check 重算的术语表不落库
    from .export import _load_template              # 延迟导入：export 依赖较多
    _, kind = _load_template(project)
    cover = {"builtin": "平台内置封面（公司模板未配置）", "client": "客户指定模板",
             "configured": "部署配置的模板"}.get(kind, f"公司统一模板（{kind}）")
    fmt = [
        {"key": "cover", "name": "封面 · 版本页", "detail": f"{cover}；版本页自动填版本、日期、状态、密级与导出编号"},
        {"key": "glossary", "name": "术语表", "detail": f"本文用到项目术语表中的 {used_terms} 个术语" if used_terms
         else "本文未用到项目术语表中的术语"},
        {"key": "revision", "name": "修订说明",
         "detail": ("首次交客户，无需修订说明" if last is None else
                    f"相对 v{last['revision']} 改动 {_seqs(changed)}（来源：批注卡、变更单、事实变动，导出前可在交付件里补写）" if changed else f"相对 v{last['revision']} 无改动")},
    ]
    return {"edition": edition, "items": items, "format": fmt,
            "blocked": any(i["level"] == BLOCK for i in items), "warnings": sum(1 for i in items if i["level"] == WARN)}
