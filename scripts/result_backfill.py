#!/usr/bin/env python3
"""#2592 处置 7（12-29 诊断，负责人“同意！”）：N1～N13 中合并即关、没有部署后现场数的 10 单补 RESULT 行。

在环境 K 部署机的仓库根目录跑一条命令（只读：不写库、不写审计、不记原文，只出条数）：
    python3 scripts/result_backfill.py > ~/result_backfill.txt
一次输出 10 行，每行 `RESULT host=K head=<提交> at=<时间> issue=<单号> 键=值 … ok=yes|no|na`（格式同 scripts/result_close.py），
由统筹把各行贴回对应单；ok=no 的才重开，ok=na 是取不到（环境或 gh 问题），不判不过。

取数三块：
  site    docker compose exec -T backend python -：在后端容器里只读查（在审去向汇总 kb-disposition 同口径、审计近 24 小时、D3 签署）。
  ci      gh run list：main 最近 --ci-runs 次 CI（push）结论；失败的 gh run view --log-failed 只数关键字命中，不落日志。
  rounds  gh：--since 起合并的 PR 打“待测试”的次数（测试机轮数）。

单号 · 键 · 判过：
  N1  #2268  agent_no_record                     == 0（Agent 补全中没有补全记录的 SRC 版本）
  N2  #2269  aged / stalled_24h / rounds_24h（另带 aged_by 按去向）aged == 0（在审最老 ≤7 天）且近 24 小时停滞轮数 == 0
  N3  #2270  code_manual                         ≤ 100（fill_stuck 的 code 类，人工卡里的文号卡点）
  N7  #2273  ci_last / ci_runs / ci_fail         main 最近一次 CI 通过（全链契约测试在 CI 内，断即红）
  N8  #2274  prs / rounds_max / over2            测过的 PR 测试机轮数都 ≤ 2（over2 == 0）
  N9  #2275  ci_runs / scws_fail / research_fail 最近 30 次 main CI 里 scws 下载与 test_research_offline_1789 失败都为 0
  N10 #2298  code_manual / code_items / code_docs code_manual ≤ 100（按原件一次处置后人工卡文号类不再积压）
  N11 #2299  idle / refetch / refetch_expired    派包为 0 时本轮重采到期驳回 == 0（计时暂停）；派包在跑时照常
  N12 #2300  expired_pending / expired_24h / human / owner_24h（另带 owner_last_h）  超 30 天未驳回 == 0，且有须人担责时近 24 小时推过负责人
  N13 #2301  d3_signed / d3_signed_major         #2309 合并后签署的 D3 中签署修订评审有“重要”项的 == 0
只用标准库；--save 把取到的计数存成 JSON，--from 用存下的计数重出（不再取数）。退出码：0 全部过或取不到，1 有不过的。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("result_close", HERE / "result_close.py")
assert _spec and _spec.loader
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)

CODE_MAX = 100
ROUNDS_MAX = 2
N13_SINCE = "2026-12-27T17:45:52+00:00"      # PR #2309 合并时间
ROUNDS_SINCE = "2026-12-28"                  # PR #2276（N8）合并后
SCWS = re.compile(r"scws", re.I)
RESEARCH = re.compile(r"test_research_offline_1789")

Gh = Callable[..., str]
Row = tuple[int, dict[str, Any], str]

# 在后端容器里跑（python - 读标准输入）。只读：不 commit、不调 execute / owner_digest、不写审计。只打印一行 JSON 计数。
SITE_SNIPPET = '''
import json
from datetime import datetime, timedelta
from sqlalchemy import func, select
from app.core.db import SessionLocal, aware, utcnow
from app.kb import disposition as dp
from app.models import AuditLog
from app.models.project import Deliverable
from app.models.quality import QualityReview

SINCE = aware(datetime.fromisoformat("%(since)s"))
with SessionLocal() as db:
    s = dp.summary(db)
    got = dp.disposition_all(db)
    day = utcnow() - timedelta(hours=24)
    rounds = [json.loads(d or "{}") for d in db.scalars(select(AuditLog.detail).where(
        AuditLog.action == dp.ACTION, AuditLog.at >= day))]
    owner = db.scalar(select(func.count()).select_from(AuditLog).where(
        AuditLog.action == dp.OWNER_ACTION, AuditLog.at >= day)) or 0
    last_owner = db.scalar(select(func.max(AuditLog.at)).where(AuditLog.action == dp.OWNER_ACTION))
    signed = major = 0
    for d in db.scalars(select(Deliverable).where(Deliverable.code == "D3", Deliverable.status == "signed")):
        if d.updated_at is None or aware(d.updated_at) < SINCE:
            continue
        signed += 1
        r = db.scalar(select(QualityReview).where(QualityReview.deliverable_id == d.id, QualityReview.status == "done")
                      .order_by(QualityReview.id.desc()).limit(1))
        if r is not None and r.revision == d.revision and r.major:
            major += 1
    print(json.dumps({
        "agent_no_record": s.get("agent_no_record", 0), "aged": s.get("aged", 0),
        "aged_by_kind": s.get("aged_by_kind") or {},
        "owner_last_h": None if last_owner is None else int((utcnow() - aware(last_owner)).total_seconds() // 3600),
        "rounds_24h": len(rounds), "stalled_rounds_24h": sum(1 for r in rounds if r.get("stalled")),
        "fill_stuck_by": s.get("fill_stuck_by") or {}, "fill_code_by": s.get("fill_code_by") or {},
        "fill_code_docs": s.get("fill_code_docs") or {},
        "dispatch_idle": dp.dispatch_idle(db), "refetch": (s.get("by_kind") or {}).get(dp.REFETCH, 0),
        "refetch_expired": sum(1 for x in got.values() if x.reason == dp.REFETCH_EXPIRED),
        "manual_expired_by": s.get("manual_expired_by") or {},
        "expired_24h": sum(sum((r.get("manual_expired_by") or {}).values()) for r in rounds),
        "human_required": s.get("human_required", 0), "owner_24h": int(owner),
        "d3_signed": signed, "d3_signed_major": major}))
'''


def _yn(ok: bool) -> str:
    return "yes" if ok else "no"


def _code_manual(site: dict[str, Any]) -> int:
    return sum(int(n) for k, n in (site.get("fill_stuck_by") or {}).items() if str(k).startswith("code"))


def _aged_by(site: dict[str, Any]) -> dict[str, str]:
    """#2598：在审超 7 天按去向分布（非零的，多到少），看 aged 卡在哪个去向；旧存档没有这项不出。"""
    by = site.get("aged_by_kind")
    if not isinstance(by, dict):
        return {}
    got = sorted(((k, int(n)) for k, n in by.items() if int(n)), key=lambda x: (-x[1], x[0]))
    return {"aged_by": ",".join(f"{k}:{n}" for k, n in got) or "none"}


def _owner_last(site: dict[str, Any]) -> dict[str, Any]:
    """#2598：距最近一次推负责人（kb.disposition_owner 审计）的小时数，从没推过为 none；旧存档没有这项不出。"""
    if "owner_last_h" not in site:
        return {}
    return {"owner_last_h": "none" if site["owner_last_h"] is None else site["owner_last_h"]}


def judge(site: dict[str, Any], ci: dict[str, Any], rounds: dict[str, Any]) -> list[Row]:
    """按单号顺序返回 (单号, 键值, ok)。某块取不到：该块的单 ok=na、err=<块>。"""
    def na(part: dict[str, Any]) -> dict[str, Any] | None:
        return {"err": part["error"]} if "error" in part else None

    rows: list[Row] = []
    if (e := na(site)) is not None:
        rows += [(n, e, "na") for n in (2268, 2269, 2270)]
    else:
        cm = _code_manual(site)
        rows += [(2268, {"agent_no_record": site["agent_no_record"]}, _yn(site["agent_no_record"] == 0)),
                 (2269, {"aged": site["aged"], "stalled_24h": site["stalled_rounds_24h"], "rounds_24h": site["rounds_24h"],
                         **_aged_by(site)},
                  _yn(site["aged"] == 0 and site["stalled_rounds_24h"] == 0 and site["rounds_24h"] > 0)),
                 (2270, {"code_manual": cm}, _yn(cm <= CODE_MAX))]
    if (e := na(ci)) is not None:
        rows.append((2273, e, "na"))
    else:
        rows.append((2273, {"ci_last": ci["last"] or "none", "ci_runs": ci["runs"], "ci_fail": ci["fail"]},
                     "na" if not ci["runs"] else _yn(ci["last"] == "success")))
    if (e := na(rounds)) is not None:
        rows.append((2274, e, "na"))
    else:
        rows.append((2274, {"prs": rounds["prs"], "rounds_max": rounds["rounds_max"], "over2": rounds["over2"]},
                     "na" if not rounds["prs"] else _yn(rounds["over2"] == 0)))
    if (e := na(ci)) is not None:
        rows.append((2275, e, "na"))
    else:
        rows.append((2275, {"ci_runs": ci["runs"], "scws_fail": ci["scws_fail"], "research_fail": ci["research_fail"]},
                     "na" if not ci["runs"] else _yn(ci["scws_fail"] == 0 and ci["research_fail"] == 0)))
    if (e := na(site)) is not None:
        rows += [(n, e, "na") for n in (2298, 2299, 2300, 2301)]
    else:
        cm = _code_manual(site)
        pend = sum(int(v) for v in (site.get("manual_expired_by") or {}).values())
        human = int(site["human_required"])
        rows += [(2298, {"code_manual": cm, "code_items": sum((site.get("fill_code_by") or {}).values()),
                         "code_docs": sum((site.get("fill_code_docs") or {}).values())}, _yn(cm <= CODE_MAX)),
                 (2299, {"idle": "yes" if site["dispatch_idle"] else "no", "refetch": site["refetch"],
                         "refetch_expired": site["refetch_expired"]},
                  _yn(not site["dispatch_idle"] or site["refetch_expired"] == 0)),
                 (2300, {"expired_pending": pend, "expired_24h": site["expired_24h"], "human": human,
                         "owner_24h": site["owner_24h"], **_owner_last(site)}, _yn(pend == 0 and (human == 0 or site["owner_24h"] > 0))),
                 (2301, {"d3_signed": site["d3_signed"], "d3_signed_major": site["d3_signed_major"]},
                  _yn(site["d3_signed_major"] == 0))]
    order = [2268, 2269, 2270, 2273, 2274, 2275, 2298, 2299, 2300, 2301]
    return sorted(rows, key=lambda r: order.index(r[0]))


def lines(site: dict[str, Any], ci: dict[str, Any], rounds: dict[str, Any], head: str, at: str) -> list[str]:
    return [rc.result_line("K", head, at, {"issue": n, **kv, "ok": ok}) for n, kv, ok in judge(site, ci, rounds)]


# ---------- 取数 ----------
def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def collect_ci(run: Gh = gh, limit: int = 30) -> dict[str, Any]:
    """main 最近 limit 次 push 触发的 CI（没结束的不算）；失败的只数日志关键字命中次数。"""
    try:
        got = json.loads(run("run", "list", "--workflow", "ci.yml", "--branch", "main", "--event", "push",
                             "--limit", str(limit), "--json", "databaseId,conclusion"))
        done = [r for r in got if r.get("conclusion")]
        scws = research = 0
        failed = [r for r in done if r["conclusion"] != "success"]
        for r in failed:
            log = run("run", "view", str(r["databaseId"]), "--log-failed")
            scws += bool(SCWS.search(log))
            research += bool(RESEARCH.search(log))
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError):
        return {"error": "gh"}
    return {"runs": len(done), "fail": len(failed), "last": done[0]["conclusion"] if done else "",
            "scws_fail": scws, "research_fail": research}


def _load_pages(text: str) -> list[dict[str, Any]]:
    """gh --paginate 多页会拼成多段 JSON 数组，逐段解析后合并。"""
    dec, i, out = json.JSONDecoder(), 0, []
    text = text.strip()
    while i < len(text):
        part, i = dec.raw_decode(text, i)
        out.extend(part)
        while i < len(text) and text[i].isspace():
            i += 1
    return out


def collect_rounds(run: Gh = gh, since: str = ROUNDS_SINCE) -> dict[str, Any]:
    """since 起合并的 PR：打“待测试”的次数即测试机轮数；没打过的（免测）不算。"""
    try:
        prs = json.loads(run("pr", "list", "--state", "merged", "--search", f"merged:>={since}", "--limit", "200",
                             "--json", "number"))
        counts = []
        for p in prs:
            ev = _load_pages(run("api", f"repos/{{owner}}/{{repo}}/issues/{p['number']}/events", "--paginate"))
            n = sum(1 for e in ev if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == "待测试")
            if n:
                counts.append(n)
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError):
        return {"error": "gh"}
    return {"prs": len(counts), "rounds_max": max(counts, default=0), "over2": sum(1 for n in counts if n > ROUNDS_MAX)}


def collect_site(dc: list[str]) -> dict[str, Any]:
    try:
        out = subprocess.run([*dc, "exec", "-T", "backend", "python", "-"], input=SITE_SNIPPET % {"since": N13_SINCE},
                             check=True, capture_output=True, text=True, encoding="utf-8").stdout
        return json.loads(out.strip().splitlines()[-1])
    except (subprocess.CalledProcessError, OSError, ValueError, IndexError):
        return {"error": "site"}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="#2592 N1～N13 无现场数 10 单补 RESULT（只读取数）")
    p.add_argument("--head", help="提交号；默认 git rev-parse --short HEAD")
    p.add_argument("--dc", default="docker compose", help="compose 命令（默认 docker compose）")
    p.add_argument("--ci-runs", type=int, default=30)
    p.add_argument("--since", default=ROUNDS_SINCE, help="测试机轮数从这天起合并的 PR 算")
    p.add_argument("--save", help="把取到的计数存成 JSON")
    p.add_argument("--from", dest="src", help="用 --save 存下的计数重出，不再取数")
    a = p.parse_args(argv)
    head = a.head or subprocess.run(["git", "rev-parse", "--short", "HEAD"], check=True, capture_output=True,
                                    text=True, cwd=HERE.parent).stdout.strip()
    if a.src:
        raw = json.loads(Path(a.src).read_text(encoding="utf-8"))
    else:
        raw = {"site": collect_site(a.dc.split()), "ci": collect_ci(limit=a.ci_runs), "rounds": collect_rounds(since=a.since)}
    if a.save:
        Path(a.save).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for ln in lines(raw["site"], raw["ci"], raw["rounds"], head, at):
        print(ln)
    return 1 if any(ok == "no" for _, _, ok in judge(raw["site"], raw["ci"], raw["rounds"])) else 0


if __name__ == "__main__":
    sys.exit(main())
