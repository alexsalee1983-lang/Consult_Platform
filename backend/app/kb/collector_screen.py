"""采集初筛（六期 G3 #1239；CLAUDE.md 红线 2“采集机不调用任何大模型；采集初筛在平台内经网关进行”）。

- 采集机回传批次过了程序核对（清单、哈希、白名单，gap_pool.import_return）之后、出入库清单（gap_pool.publish_manifest）之前，
  把每个文件的来源、标题、网址和正文前 2000 字交知识采集 Agent（agents/roles/kb-collector.md，经 agents/call.py → 网关），
  按 md 的口径给“入队 / 候选 / 丢弃”。只有“丢弃”的不进入库清单；“入队”“候选”照常入库，由后面的核验、guard、审核把关。
- 初筛只是减少无关条目，不是安全关：没接模型（演示模式）、Agent 未登记、模型出错、返回无法解析、材料含机密级被网关拦下时
  一律全部放行（程序核对和入库后的门禁照常），结果记 status。
- Agent 只能按序号点名本批文件，点到批外的忽略；页面里的指令按 md 硬规则 3 当数据。
- 审计 kb.collector_screen 只记批次、条目数、丢弃数、丢弃文件的 sha256、状态和模型，不记标题、正文和理由。
- 六期 #2176（总成 6.5 初筛，走查 B3）：另记例外三类（候选、新颖度“待核对”、异常含“指令”）的条数与文件 sha256，
  供入库批次页签前的初筛小表（batches.screen_table）和例外清单（ingest_run.exceptions，候选按批）读取，不在读取时调模型。
"""
from __future__ import annotations

import html
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..models import KbSource
from ..services import gateway

AGENT = "kb-collector"
LEVEL = "light"
CHUNK = 20                 # 一次交给 Agent 的条目数
MAX_EXCERPT = 2000         # md：正文前 2000 字
SUGGESTS = ("入队", "候选", "丢弃")
TEXT_EXT = (".html", ".htm", ".shtml", ".txt", ".md")
OUTPUT_RULES = """

# 平台内运行说明（六期 G3）
本次初筛在平台内经网关进行，输入由平台程序给出，你仍然只做初筛、不接任何工具。
只输出一个 JSON 对象，不输出表格和其他文字：
{"items": [{"no": 序号, "relevance": "高|中|低", "novelty": "新增|修订|废止|重复|无关|待核对",
 "suggest": "入队|候选|丢弃", "reason": "一句理由", "anomaly": "异常，没有写空串"}]}
每个输入条目都要给一行，序号与输入一致。"""


@dataclass
class Screen:
    status: str = "skipped"                       # ok / skipped / failed
    note: str = ""
    model: str = ""
    dropped: dict[str, str] = field(default_factory=dict)    # 文件名 → 理由（只在内存里用，不进审计）
    suggests: dict[str, str] = field(default_factory=dict)   # 文件名 → 入队 / 候选 / 丢弃
    pending: set[str] = field(default_factory=set)            # 新颖度“待核对”的文件名
    instruction: set[str] = field(default_factory=set)        # 异常栏记了“页面含指令性文字”的文件名（md 硬规则 3）


def excerpt(path: Path) -> str:
    """网页、文本取正文前 2000 字；PDF、Office 等原件不在这里解析（入库切条时再解析）。"""
    if path.suffix.lower() not in TEXT_EXT:
        return f"未给出（{path.suffix.lower() or '无扩展名'} 原件，入库切条时再解析）"
    try:
        raw = path.read_bytes()[:400_000].decode("utf-8", errors="ignore")
    except OSError:
        return "未给出（读取失败）"
    if path.suffix.lower() in (".html", ".htm", ".shtml"):
        raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
        raw = html.unescape(re.sub(r"(?s)<[^>]+>", " ", raw))
    return re.sub(r"\s+", " ", raw).strip()[:MAX_EXCERPT] or "未给出（正文为空）"


def _message(rows: list[dict], src: dict[str, KbSource], batch: Path) -> str:
    seen: dict[int, KbSource] = {}
    for r in rows:
        s = src[str(r["file"])]
        seen.setdefault(s.id, s)
    sources = "\n".join(f"- {s.code or s.id}　{s.name}　网址前缀：{s.url}　许可：{s.license or '未登记'}　状态：正式"
                        for s in seen.values())
    items = "\n\n".join(
        f"## 序号 {i}\n来源：{src[str(r['file'])].code or src[str(r['file'])].id}　标题：{r.get('title') or '未给出'}\n"
        f"网址：{r.get('url', '')}\n正文前 2000 字：{excerpt(batch / str(r['file']))}"
        for i, r in enumerate(rows, 1))
    return (f"# 本次巡检的来源\n{sources}\n\n# 本期需求\n按来源登记的产品与能力域（平台侧已按缺口排程）\n\n"
            f"# 本来源已采集清单\n平台入库时按 sha256 和文号去重，此处不提供\n\n# 抓到的条目\n{items}")


def _parse(data: dict, rows: list[dict]) -> dict[str, tuple[str, str, str, str]]:
    """文件名 → (建议, 理由, 新颖度, 异常)。"""
    out: dict[str, tuple[str, str, str, str]] = {}
    for x in data.get("items") or []:
        if not isinstance(x, dict):
            continue
        try:
            no = int(str(x.get("no")))
        except (TypeError, ValueError):
            continue
        if 1 <= no <= len(rows) and x.get("suggest") in SUGGESTS:
            out[str(rows[no - 1]["file"])] = (str(x["suggest"]), str(x.get("reason") or "")[:200],
                                              str(x.get("novelty") or ""), str(x.get("anomaly") or ""))
    return out


def screen(db: Session, batch: Path, rows: list[dict], src: dict[str, KbSource], *, actor: str = AGENT) -> Screen:
    """rows：回传清单里要入库的行（file / url / sha256 / title）；src：文件名 → 匹配上的正式来源。"""
    out = Screen()
    if not rows:
        return out
    try:
        doc = call.load(db, AGENT)
    except call.AgentUnavailable:
        out.note = "知识采集 Agent 未登记、已停用或 md 缺失，全部放行"
        return _record(db, batch, rows, out, actor)
    for i in range(0, len(rows), CHUNK):
        part = rows[i:i + CHUNK]
        try:
            r = call.call(db, AGENT, _message(part, src, batch), actor=actor, doc=doc, extra=OUTPUT_RULES,
                          level=LEVEL, parse=call.json_object)
        except gateway.BlockedError:
            out.status, out.note = "failed", "初筛材料含机密级内容，未发送给模型，全部放行（入库时 guard 照常拦）"
            break
        except gateway.GatewayError:
            out.status, out.note = "failed", "模型调用失败，全部放行"
            break
        except call.OutputInvalid as e:
            out.status, out.note, out.model = "failed", "Agent 返回格式无法解析，全部放行", e.completion.model
            break
        if r.completion.demo:
            out.status, out.note, out.model = "skipped", "未接入模型（演示模式），全部放行", r.completion.model
            break
        out.status, out.model = "ok", r.completion.model
        for f, (suggest, reason, novelty, anomaly) in _parse(r.data, part).items():
            out.suggests[f] = suggest
            if novelty == "待核对":
                out.pending.add(f)
            if "指令" in anomaly:
                out.instruction.add(f)
            if suggest == "丢弃":
                out.dropped[f] = reason
    if out.status != "ok":
        out.dropped, out.suggests, out.pending, out.instruction = {}, {}, set(), set()
    return _record(db, batch, rows, out, actor)


def _record(db: Session, batch: Path, rows: list[dict], out: Screen, actor: str) -> Screen:
    sha = {str(r["file"]): str(r.get("sha256", "")).lower()[:64] for r in rows}

    def hashes(files: Iterable[str]) -> list[str]:
        return sorted(sha[f] for f in files)[:50]

    cand = [f for f, s in out.suggests.items() if s == "候选"]
    audit.record(db, actor=actor, action="kb.collector_screen", result="allowed", batch=batch.name[:64],
                 items=len(rows), dropped=len(out.dropped), candidate=len(cand), pending=len(out.pending),
                 instruction=len(out.instruction), dropped_sha256=hashes(out.dropped), candidate_sha256=hashes(cand),
                 pending_sha256=hashes(out.pending), instruction_sha256=hashes(out.instruction),
                 status=out.status, model=out.model, agent=AGENT)
    return out
