"""六期 B64：待挂载池、聚类出本体变更卡、换版自动重挂（docs/知识中心整体架构.md v3.2 3.4、3.5，第六节第 5 步）。

接 B63（control_link.py），不新增表、不新增依赖，与 B72（demand_discovery.py）同一做法：池和卡现算，处理结果记审计。

- **待挂载池**：control_link 规则挂不上、Agent 只给中低置信候选的条目（review_role=control_link、decision=flag，
  条目仍没挂控制项）。条目不丢；健康页（GET /api/kb/health/link-pool）和“我的任务”只出一张汇总卡给知识管理员，不逐条推人。
- **聚类**：池里每条都带 Agent 已按清单给出的候选控制项（flag 的前提就是有中低置信候选），程序规则按
  “产品 × 首选候选控制项”（中先于低、编号序）分组即可全部分开，不需要再调 Agent 聚类（必要性阶梯：已有数据够用）。
  同类 ≥ CLUSTER_MIN 条 → 一张“本体变更卡”给知识专家：提议在该控制项下新增检查点，附理由、候选映射（各候选控制项及条数）
  和例子条目编号；< CLUSTER_MIN 不出卡。
- **认可**（知识专家）：专家写检查点目标（过机密级检测和资质用语检查），才在控制项目录（库里 kb_control_checkpoints，
  status=draft）加检查点，并把同类条目挂到该控制项（source=manual，按人工写的算，换版重挂不动）；认可前不改目录，
  随镜像发布的 knowledge/controls/v0.yaml 平台从不改写。不采纳：这批条目留在池里，不再重复出卡。
- **换版重挂**：产品配置（products/*.yaml）、mappings_v0.yaml、v0.yaml 内容指纹变化时（worker 每天在补挂前查一次），
  只对自动挂的条目（控制项标签全是 source=auto）重跑挂载：规则能挂按规则，否则保留目录里仍有的编号；都不剩就清空，
  并把该版本的 Agent 判断记录标为 stale，让 Agent 按新清单重判。人工写的 control_ids 不动。池里候选已不在目录的也标 stale
  重判。幂等：指纹没变不跑；同一指纹跑两次结果一样。B70 对账是现算的，清掉挂载缓存后当天快照即按新挂载算。
- **60 天时限**（B83，X5，`docs/知识中心规划定稿.md` 第十一节）：入池 60 天内，换版重挂时池里条目规则能挂就自动挂（source=auto）；
  满 60 天仍没挂上的降为“普通参考”：条目照常发布、检索可见，但不再计入待挂载池、本体变更卡和健康度，也不再自动挂；
  worker 每天把新降级的版本编号记一次审计（kb.pool_expire）。入池时间按 Agent 判断记录的 created_at。
- **核对**（#1238，定稿 §三.5）：专家认可出的检查点由知识管理员核对编号与资质边界用语；作者（认可并写目标的专家）
  不能自审。核对通过只记审计；退回把该检查点标 returned（不删）。
- 审计只记编号和计数，不记条目正文、标题和专家写的目标原文（只记长度）。
资质边界：检查点是差距分析的评估维度，不是测评或认证判定项。
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import KNOWLEDGE_ADMIN, roles_of
from ..models import (AuditLog, KbControl, KbControlCheckpoint, KbExpertProfile, KbItem, KbItemLabel, KbReview, KbVersion,
                      User)
from . import control_link, controls, labels
from ..core.db import aware
from ..core.errors import ServiceError

CLUSTER_MIN = 3
POOL_LIMIT = 5000
EXAMPLES = 5
STALE = control_link.STALE
DECIDE_ACTION = "kb.ontology_change"
RELINK_ACTION = "kb.control_relink"
EXPIRE_ACTION = "kb.pool_expire"    # B83：满 60 天降为普通参考
POOL_DAYS = 60
CHECK_ACTION = "kb.ontology_check"    # #1238：知识管理员核对专家认可的本体变更（编号与措辞），作者不能自审
LINK_ACTION = "kb.pool_link"          # #911：知识管理员 / 知识专家在待挂载池逐条确认挂哪个控制项
ENTRY_LIMIT = 50
DECISIONS = {"accept": "认可", "dismiss": "不采纳"}
LINK = "/kb/card/pool?ref={ref}"             # 六期 A156：单卡处理页
LOW_LINK = "/kb/card/low"                   # #1234 K2 ②：汇总卡（确认低置信标签）卡内逐条挂
CHECK_LINK = "/kb/card/pool-check?ref={ref}"  # #1264：本体变更待核对单卡页（ref = 检查点编号）
_RANK = {"中": 0, "低": 1}


class PoolError(ServiceError):
    pass


def _ref(*parts: str) -> int:
    return int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:7], 16)


def _cands(r: KbReview) -> list[str]:
    rows = [x for x in (r.findings or {}).get("candidates") or [] if isinstance(x, dict) and x.get("id")]
    rows.sort(key=lambda x: (_RANK.get(str(x.get("confidence")), 2), str(x["id"])))
    return [str(x["id"]) for x in rows]


def _split(db: Session, now: datetime | None = None, body: bool = False) -> tuple[list[KbReview], list[KbReview]]:
    """(60 天内的池条目, 满 60 天降为普通参考的)。body：要不要带版本正文（只有重新匹配挂点要）。"""
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=POOL_DAYS)
    live: list[KbReview] = []
    old: list[KbReview] = []
    for r in control_link.exceptions(db, POOL_LIMIT, body=body):
        (old if aware(r.created_at) <= cutoff else live).append(r)
    return live, old


def _entries(db: Session, now: datetime | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """只读路径的 (池条目, 降级条目)：与 _split 同口径，只取列不建 ORM（#1403：全量套件遗留几十条时 summary 逐条建实例）。"""
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=POOL_DAYS)
    rows = db.execute(select(KbReview.version_id, KbReview.created_at, KbReview.findings, KbItem.doc_id, KbItem.product,
                             KbItem.control_ids, KbVersion.title)
                      .join(KbVersion, KbVersion.id == KbReview.version_id)
                      .join(KbItem, (KbItem.id == KbVersion.item_id) & (KbItem.current_version_id == KbVersion.id))
                      .where(KbReview.reviewer == control_link.REVIEWER, KbReview.review_role == control_link.ROLE,
                             KbReview.decision == "flag", KbItem.retired.is_(False))
                      .order_by(KbReview.id))
    live: list[dict[str, Any]] = []
    old: list[dict[str, Any]] = []
    n = 0
    for r in rows:
        if r.control_ids:
            continue
        e = {"version_id": r.version_id, "doc_id": r.doc_id, "product": r.product, "title": r.title,
             "candidates": _cands(r), "since": r.created_at}   # type: ignore[arg-type]
        (old if aware(r.created_at) <= cutoff else live).append(e)
        n += 1
        if n >= POOL_LIMIT:
            break
    return live, old


def pool(db: Session, now: datetime | None = None) -> list[dict[str, Any]]:
    """待挂载池（入池 60 天内）：(条目, 版本, 候选控制项)；只编号与候选，不含正文。"""
    return _entries(db, now)[0]


def expired(db: Session, now: datetime | None = None) -> list[dict[str, Any]]:
    """B83：满 60 天仍没挂上、已降为普通参考的条目（检索可见，不计健康度）。"""
    return _entries(db, now)[1]


def expired_versions(db: Session, now: datetime | None = None) -> set[int]:
    return {e["version_id"] for e in _entries(db, now)[1]}


def expire(db: Session, now: datetime | None = None, actor: str = "system") -> int:
    """把新满 60 天的版本记一次审计（只记编号和计数）；返回本次新降级条数。"""
    done: set[int] = set()
    for (d,) in db.execute(select(AuditLog.detail).where(AuditLog.action == EXPIRE_ACTION)):
        try:
            done |= {int(x) for x in json.loads(d or "{}").get("versions") or []}
        except (ValueError, TypeError):
            continue
    new = sorted(expired_versions(db, now) - done)
    if new:
        audit.record(db, actor=actor, action=EXPIRE_ACTION, result="allowed", count=len(new), versions=new,
                     days=POOL_DAYS)
    return len(new)


def _decided(db: Session) -> set[int]:
    done: set[int] = set()
    for (d,) in db.execute(select(AuditLog.detail).where(AuditLog.action == DECIDE_ACTION)):
        try:
            done |= {int(x) for x in json.loads(d or "{}").get("versions") or []}
        except (ValueError, TypeError):
            continue
    return done


def clusters(db: Session, min_size: int = CLUSTER_MIN) -> list[dict[str, Any]]:
    """池里同类（产品 × 首选候选控制项）≥ min_size 条的分组 = 待处理的本体变更卡；处理过的条目不再计入。"""
    done = _decided(db)
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for e in pool(db):
        if e["candidates"] and e["version_id"] not in done:
            groups.setdefault((e["product"], e["candidates"][0]), []).append(e)
    names: dict[str, str] | None = None
    out = []
    for (product, control), rows in sorted(groups.items()):
        if len(rows) < min_size:
            continue
        if names is None:                              # #902：没有成类的不读控制项目录
            names = {c: n for c, _, _, n in control_link._catalog()}
        rows.sort(key=lambda e: e["version_id"])
        mapping = Counter(c for e in rows for c in e["candidates"])
        out.append({
            "ref_id": _ref(product, control, str(rows[0]["version_id"])), "product": product, "control": control,
            "control_name": names.get(control, ""), "kind": "checkpoint", "size": len(rows),
            "reason": f"{len(rows)} 条条目规则挂不上、Agent 只给中低置信，首选候选都是 {control}，"
                      f"可能缺一个更细的检查点",
            "mapping": [{"id": c, "count": n} for c, n in sorted(mapping.items(), key=lambda x: (-x[1], x[0]))],
            "examples": [e["doc_id"] for e in rows[:EXAMPLES]], "titles": [e["title"] for e in rows[:EXAMPLES]],
            "versions": [e["version_id"] for e in rows], "created_at": rows[0]["since"],
        })
    return out


def _title(c: dict[str, Any]) -> str:
    return f"本体变更：{c['control']} 下新增检查点（{c['size']} 条待挂）"


def tasks(db: Session) -> list[dict[str, Any]]:
    """给知识专家的本体变更卡。"""
    return [{"kind": "ontology_change", "ref_id": c["ref_id"], "title": _title(c), "link": LINK.format(ref=c["ref_id"]), "hits": c["size"],
             "created_at": c["created_at"]} for c in clusters(db)]


def summary(db: Session) -> dict[str, Any]:
    rows, old = _entries(db)
    return {"count": len(rows), "by_product": dict(sorted(Counter(e["product"] for e in rows).items())),
            "oldest": min((e["since"] for e in rows), default=None), "reference": len(old)}


def scope(db: Session, user: User | None) -> set[str] | None:
    """v4 F15：知识专家只看、只挂本专业（专家档案的产品）；知识管理员、没填档案的专家不限（None）。"""
    if user is None or KNOWLEDGE_ADMIN in roles_of(db, user.id):
        return None
    p = db.scalar(select(KbExpertProfile).where(KbExpertProfile.username == user.username))
    return set(p.products) if p and p.products else None


def _control_row(db: Session, code: str) -> KbControl | None:
    return db.scalar(select(KbControl).where(KbControl.code == code)
                     .order_by(KbControl.catalog_version.desc(), KbControl.id.desc()))


def _next_seq(db: Session, row: KbControl) -> int:
    return 1 + max(db.scalars(select(KbControlCheckpoint.seq).where(KbControlCheckpoint.control_id == row.id)),
                   default=0)


def _current(db: Session, code: str) -> dict[str, Any]:
    """总成 6.0 第 5 条差异视图：本体变更卡左栏 = 该控制项现行检查点，右栏多出的一行 = 认可后要加的检查点编号。"""
    row = _control_row(db, code)
    if row is None:
        return {"checkpoints": [], "next_checkpoint": ""}
    cps = db.scalars(select(KbControlCheckpoint).where(KbControlCheckpoint.control_id == row.id)
                     .order_by(KbControlCheckpoint.seq, KbControlCheckpoint.id))
    return {"checkpoints": [{"code": p.code, "objective": p.objective} for p in cps],
            "next_checkpoint": f"{row.code}.p{_next_seq(db, row)}"[:48]}


def listing(db: Session, user: User | None = None) -> dict[str, Any]:
    s = summary(db)
    mine = scope(db, user)
    cards = [{k: c[k] for k in ("ref_id", "product", "control", "control_name", "kind", "size", "reason", "mapping",
                                "examples", "titles")} | {"title": _title(c)} | _current(db, c["control"])
             for c in clusters(db) if mine is None or c["product"] in mine]
    entries = [{k: e[k] for k in ("version_id", "doc_id", "product", "title", "candidates")}
               for e in pool(db) if mine is None or e["product"] in mine][:ENTRY_LIMIT]
    return {"pool": s | {"oldest": s["oldest"].isoformat() if s["oldest"] else None}, "cards": cards,
            "entries": entries, "checks": [x for x in checks(db) if mine is None or x["product"] in mine]}


def link(db: Session, user: User, version_id: int, control_ids: list[str]) -> dict[str, Any]:
    """#911：待挂载池逐条确认（按人工写的算，换版重挂不动）；挂上后条目自然出池。"""
    r = next((x for x in _split(db)[0] if x.version_id == version_id), None)
    mine = scope(db, user)
    if r is None or (mine is not None and r.version.item.product not in mine):
        raise PoolError(404, "这条不在待挂载池里或已处理")
    ids = list(dict.fromkeys(str(c).strip().upper() for c in control_ids if str(c).strip()))
    if not ids:
        raise PoolError(422, "至少选一个控制项")
    codes = {c for c, _, _, _ in control_link._catalog()}
    if any(c not in codes for c in ids):
        raise PoolError(422, "控制项不在当前目录里")
    item = r.version.item
    item.control_ids = ids
    labels.sync(db, item, source="manual")
    db.commit()
    audit.record(db, actor=user.username, action=LINK_ACTION, result="allowed", version=version_id,
                 doc_id=item.doc_id, product=item.product, controls=ids,
                 from_candidates=all(c in _cands(r) for c in ids))
    return {"version_id": version_id, "doc_id": item.doc_id, "control_ids": ids}


def decide(db: Session, user: User, ref_id: int, decision: str, objective: str = "") -> dict[str, Any]:
    """认可：目录加检查点（draft）并把同类条目挂到该控制项；不采纳：这批条目不再出卡。"""
    if decision not in DECISIONS:
        raise PoolError(422, "decision 只能是 accept 或 dismiss")
    c = next((x for x in clusters(db) if x["ref_id"] == ref_id), None)
    if c is None:
        raise PoolError(404, "本体变更卡不存在或已处理")
    checkpoint = ""
    linked = 0
    if decision == "accept":
        objective = objective.strip()
        if len(objective) < 4:
            raise PoolError(422, "认可须写检查点目标（至少 4 个字）")
        try:
            controls._check_text("检查点目标", objective)
        except controls.ControlDataError as e:
            raise PoolError(422, str(e)) from e
        row = _control_row(db, c["control"])
        if row is None:
            raise PoolError(409, "控制项目录还没导入这个控制项")
        seq = _next_seq(db, row)
        checkpoint = f"{row.code}.p{seq}"[:48]
        db.add(KbControlCheckpoint(control_id=row.id, code=checkpoint, seq=seq, objective=objective[:500],
                                   methods=["examine"], status="draft"))
        for vid in c["versions"]:
            v = db.get(KbVersion, vid)
            item = v.item if v else None
            if item and item.current_version_id == vid and not item.control_ids and not item.retired:
                item.control_ids = [c["control"]]
                labels.sync(db, item, source="manual")
                linked += 1
        db.commit()
    audit.record(db, actor=user.username, action=DECIDE_ACTION, result=decision, ref_id=ref_id,
                 product=c["product"], control=c["control"], checkpoint=checkpoint, size=c["size"], linked=linked,
                 versions=c["versions"], examples=c["examples"], length=len(objective))
    return {"ref_id": ref_id, "decision": decision, "checkpoint": checkpoint, "linked": linked}


def _accepted(db: Session) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for actor, d in db.execute(select(AuditLog.actor, AuditLog.detail).where(AuditLog.action == DECIDE_ACTION,
                                                                           AuditLog.result == "accept")
                               .order_by(AuditLog.id)):
        try:
            x = json.loads(d or "{}")
        except ValueError:
            continue
        if x.get("checkpoint"):
            out.append((actor, x))
    return out


def checked_codes(db: Session, codes: set[str]) -> set[str]:
    """已核对的检查点：SQL 侧只取 detail 含这些编号的核对审计（不读全表）。"""
    if not codes:
        return set()
    hit = or_(*[AuditLog.detail.contains(c) for c in codes])
    return {c for c in (json.loads(d or "{}").get("checkpoint")
                        for d in db.scalars(select(AuditLog.detail).where(AuditLog.action == CHECK_ACTION, hit))) if c in codes}


def checks(db: Session) -> list[dict[str, Any]]:
    """待知识管理员核对的本体变更（专家已认可、还没核对）。"""
    acc = _accepted(db)
    done = checked_codes(db, {x["checkpoint"] for _, x in acc})
    out = []
    for actor, x in acc:
        if x["checkpoint"] in done:
            continue
        row = db.scalar(select(KbControlCheckpoint).where(KbControlCheckpoint.code == x["checkpoint"]))
        out.append({"checkpoint": x["checkpoint"], "control": x.get("control"), "product": x.get("product"),
                    "author": actor, "objective": row.objective if row else ""})
    return out


def check(db: Session, user: User, checkpoint: str, ok: bool) -> dict[str, Any]:
    """知识管理员核对编号与措辞：通过只记审计；退回把检查点标 returned。作者不能自审。"""
    c = next((x for x in checks(db) if x["checkpoint"] == checkpoint), None)
    if c is None:
        raise PoolError(404, "没有待核对的这条本体变更")
    if c["author"] == user.username:
        raise PoolError(403, "作者不能自审，请由另一位知识管理员核对")
    if not ok:
        row = db.scalar(select(KbControlCheckpoint).where(KbControlCheckpoint.code == checkpoint))
        if row is not None:
            row.status = "returned"
            db.commit()
    audit.record(db, actor=user.username, action=CHECK_ACTION, result="ok" if ok else "rejected",
                 checkpoint=checkpoint, control=c["control"], product=c["product"], author=c["author"])
    return {"checkpoint": checkpoint, "ok": ok}


# ---- 换版重挂 ----

def fingerprint(base: Path | None = None) -> str:
    from ..products.config import catalog_dir

    root = base or catalog_dir()
    files = [root / control_link.MAPPINGS_FILE, root / control_link.CATALOG_FILE,
             *sorted((root / "products").glob("*.yaml"))]
    h = hashlib.sha256(control_link.RULE.encode() + b"|")
    for f in files:
        if f.is_file():
            h.update(f.relative_to(root).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def _last_fp(db: Session) -> str | None:
    d = db.scalar(select(AuditLog.detail).where(AuditLog.action == RELINK_ACTION).order_by(AuditLog.id.desc()))
    try:
        return json.loads(d).get("fp") if d else None
    except ValueError:
        return None


def _stale(db: Session, version_id: int) -> None:
    for r in db.scalars(select(KbReview).where(KbReview.version_id == version_id,
                                              KbReview.reviewer == control_link.REVIEWER,
                                              KbReview.review_role == control_link.ROLE,
                                              KbReview.decision != STALE)):
        r.decision = STALE


def relink(db: Session, *, base: Path | None = None, actor: str = "system", force: bool = False) -> dict[str, Any] | None:
    """配置或目录指纹变了才跑（force 强制）；返回计数，没跑返回 None。会提交。"""
    fp = fingerprint(base)
    if not force and fp == _last_fp(db):
        return None
    control_link.index.cache_clear()
    control_link._catalog.cache_clear()
    codes = {c for c, _, _, _ in control_link._catalog(base)}
    srcs: dict[int, set[str]] = {}
    for item_id, src in db.execute(select(KbItemLabel.item_id, KbItemLabel.source).where(KbItemLabel.kind == "control")):
        srcs.setdefault(item_id, set()).add(src)
    rows = db.execute(select(KbItem, KbVersion).join(KbVersion, KbVersion.id == KbItem.current_version_id)
                      .where(KbItem.retired.is_(False))).all()
    scanned = changed = cleared = 0
    for item, v in rows:
        if not item.control_ids or srcs.get(item.id) != {"auto"}:
            continue                                    # 人工写的（或来源不明的）不动
        scanned += 1
        new = control_link.suggest(v.title, v.body, ref_document=v.ref_document, ref_code=v.ref_code,
                                   product=item.product, base=base) or [c for c in item.control_ids if c in codes]
        if new == list(item.control_ids):
            continue
        item.control_ids = new
        labels.sync(db, item, source="auto")
        changed += 1
        if not new:
            cleared += 1
            _stale(db, v.id)                            # 让 Agent 按新清单重判
    reset = pool_linked = 0
    live, _old = _split(db, body=True)
    for r in live:                                      # B83：入池 60 天内遇匹配挂点自动挂
        v, item = r.version, r.version.item
        new = control_link.suggest(v.title, v.body, ref_document=v.ref_document, ref_code=v.ref_code,
                                   product=item.product, base=base)
        if new:
            item.control_ids = new
            labels.sync(db, item, source="auto")
            pool_linked += 1
        elif any(c not in codes for c in _cands(r)):
            r.decision = STALE
            reset += 1
    db.commit()
    audit.record(db, actor=actor, action=RELINK_ACTION, result="allowed", fp=fp, scanned=scanned, changed=changed,
                 cleared=cleared, pool_reset=reset, pool_linked=pool_linked)
    return {"fp": fp, "scanned": scanned, "changed": changed, "cleared": cleared, "pool_reset": reset,
            "pool_linked": pool_linked}
