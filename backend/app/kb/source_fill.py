"""依据原文核验没过先交知识审核 Agent 补全（issue 1986，负责人 2026-12-22：“知识审核Agent要干活，别把事情都扔给人工”）。

- kb-source-publish（app/kb/autopublish.py）核验没过的规则全在 FILLABLE（清单缺文号、施行日期 / 现行状态、文字识别置信度低）
  且清单写的现行状态是“现行”时，条款照常提交待审，但不直接算人工：每份排一个后台任务 kb.source_fill。
- 任务里知识审核 Agent（kb-reviewer，经 agents/call.py → gateway，role="review"，不授权工具）从原件正文读出文号或标准号、
  发布机关、施行日期、是否废止，返回 JSON；程序再核一遍：补出的文号必须在原文里逐字出现（只忽略空白和括号写法）、
  施行日期能在原文里定位且不晚于今天、Agent 没读到废止。核过的视同清单已写，重跑 sources.verify，全过即自动发布
  （auto_review=agent，审核记录 reviewer=agent:kb-reviewer、review_role=agent_fill），按 KB_SAMPLE_RATE_AGENT 抽检，
  暂停沿用 issue 1976（autopublish.suspended / watch_pause）。
- 只有这些才转人工：Agent 拿不准、程序复核不一致（编的文号原文里没有、日期定位不到）、Agent 读到已废止或未施行、
  文字识别件 Agent 也读不清、命中机密级（不发给模型）或资质用语、模型不可用。转人工的版本上记一条 decision=flag 的审核意见：
  Agent 做了什么、卡在哪一项（findings.source_fill）。sha256 不一致、官方来源不在白名单、漏切不交 Agent（见 autopublish）。
- 补全结果记在审核意见 findings.source_fill.filled（字段名 → 值，值是公开法规元数据，不是客户数据）；之后用同一原件
  （sha256 相同）重跑清单时 prior() 拿来回填，免得每跑一次又补一次。
- 审计 kb.source_fill 只记标题哈希、规则、补全字段名与计数，不记原文。
"""
from __future__ import annotations

import csv
import dataclasses
import hashlib
import json
import logging
import os
import re
import secrets
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..core.db import utcnow
from ..models import AuditLog, Job, KbItem, KbReview, KbVersion
from ..services import gateway, jobs
from . import autopublish, candidate, doc_code, parse, sources
from . import review as rv

AGENT = "kb-reviewer"
REVIEWER = f"agent:{AGENT}"
ROLE = "agent_fill"
JOB = "kb.source_fill"
BACKFILL_JOB = "kb.source_fill_backfill"         # #2106：回扫在 worker 后台跑，CLI 只排队
DB_CHUNK = 20                                    # #2106：库内回扫每个后台任务核几份原件，排完续排下一段
log = logging.getLogger(__name__)
FILLABLE = ("code", "timely", "ocr_confidence")
STUCK = {"agent": "Agent 不可用或拿不准", "no_file": "原件在 worker 里不存在（路径映射不一致）",
         "no_target": "切出的条目对不上在审版本", "code": "文号或标准号原文里找不到", "timely": "施行日期或现行状态核不过",
         "ocr_confidence": "文字识别件 Agent 也读不清", "confidential": "原件含机密级内容，未发送给模型",
         "boundary": "条款含测评 / 认证结论用语", "verify": "补全后程序复核仍未通过", "changed": "原件与待审版本不一致",
         "paused": "Agent 已补全，因自动发布暂停转人工",
         # #2268 N1：积压回扫不交 Agent 的原因（跳过记录 skip=True，定去向按它分到重采或人工）
         "no_manifest": "清单里找不到这份原件（按名称、原网址）", "missing": "原件文件不存在", "parse": "原件解析失败",
         "sha256": "原件 sha256 与清单不一致或清单没写", "official_source": "原网址不在官方白名单",
         "complete": "没有切出条款", "continuous": "条号不连续（疑似漏切）", "status": "清单写的不是“现行”",
         "error": "回扫解析或核对出错"}
# #2117 B86：临时卡点（自动发布暂停、模型不可用类）恢复后允许回扫重排，每条最多再排 FILL_RETRY 次；
# 其余卡点（文号、机密级、资质用语、复核、原件变了、对不上、Agent 拿不准）是永久卡点，转人工不再重排
FILL_RETRY = 3
TEMP_NOTES = ("知识审核 Agent 未登记、已停用或 md 缺失", "模型调用失败", "Agent 返回格式无法解析", "未接入模型（演示模式）")
HEAD_CHARS = 6_000
TAIL_CHARS = 2_000
COPY = ("title", "summary", "applicability", "source_detail", "ref_document", "ref_version", "ref_status", "ref_code",
        "ref_replaced_by", "effective_date")
OUTPUT_RULES = """
---
# 平台调用说明（依据原文元数据补全）
本次不是条目审核：下载清单缺了下面这份官方原件的部分元数据，请**只根据给出的原件正文**读出，**只输出一个 JSON 对象**：
{"code": "文号或标准号，照原文逐字抄写；原文没有就留空",
 "has_code": "原文是否载有文号或标准号：true / false；原文确实没有写 false，拿不准写 true", "publisher": "发布机关，照原文抄写；没有留空",
 "effective": "施行日期 YYYY-MM-DD；原文没写具体日期留空", "published": "发布（印发）日期 YYYY-MM-DD；原文没写留空",
 "status": "current | repealed | unknown",
 "version": "法律原文不载主席令号时，照原文抄写通过（修正）日期那一句，如“2016年11月7日第十二届全国人民代表大会常务委员会第二十四次会议通过”；其他留空",
 "readable": true, "sure": true, "note": "一句话说明"}
status：原文写明废止、失效或被替代写 repealed；看不出写 unknown；正常写 current。readable：正文是否清楚可读
（文字识别件乱码、缺字严重写 false）。原文里找不到的一律留空，不要凭记忆补，平台会逐字核对；拿不准 sure 写 false。"""


def fillable(d: sources.Doc, failed: list[str]) -> bool:
    """核验没过的规则全是 Agent 读原文能补的；清单本身标了废止 / 替代的是真例外，不交 Agent。"""
    return bool(failed) and set(failed) <= set(FILLABLE) and ("timely" not in failed or d.status == "current")


def available(db: Session) -> str:
    """Agent 补全可用时返回空串，否则返回原因（KB_AGENT_AUTO_PUBLISH 关或 Agent 自动发布暂停）。"""
    return autopublish.suspended(db, autopublish.AGENT)


def _doc_json(d: sources.Doc) -> dict:
    out = dataclasses.asdict(d)
    out["effective"] = d.effective.isoformat() if d.effective else None
    return out


def _doc(data: dict) -> sources.Doc:
    fields = {f.name for f in dataclasses.fields(sources.Doc)}
    d = sources.Doc(**{k: v for k, v in data.items() if k in fields})
    d.effective = date.fromisoformat(data["effective"]) if data.get("effective") else None
    return d


def payload(operator: str, d: sources.Doc, path: Path, failed: list[str], batch: str = "",
            retry_code: bool = False) -> dict:
    out = {"doc": _doc_json(d), "path": str(path), "operator": operator, "failed": failed, "batch": batch}
    if retry_code:
        out["retry_code"] = True
    return out


def enqueue(db: Session, operator: str, d: sources.Doc, path: Path, failed: list[str], batch: str = "",
            retry_code: bool = False) -> int | None:
    return jobs.enqueue(db, JOB, payload(operator, d, path, failed, batch, retry_code), created_by=operator,
                        max_attempts=3)


def prior(db: Session, d: sources.Doc) -> sources.Doc:
    """同一原件（sha256 相同）上次 Agent 补全并核过的元数据回填到清单行，清单已写的字段不覆盖。"""
    filled = _prior_filled(db, d)
    if filled:
        if filled.get("code") and not d.code.strip():
            d = dataclasses.replace(d, code=str(filled["code"]))
        if filled.get("publisher") and not d.publisher.strip():
            d = dataclasses.replace(d, publisher=str(filled["publisher"]))
        if filled.get("code_exempt") and not d.code.strip():      # B87：沿用上次核过的无文号公开资料归类
            d = dataclasses.replace(d, code_exempt=True)
        if filled.get("published") and not d.published.strip():
            d = dataclasses.replace(d, published=str(filled["published"]))
        if filled.get("version") and "通过" not in d.version:
            d = dataclasses.replace(d, version=str(filled["version"]))
        if filled.get("effective") and (d.effective is None or d.effective > date.today()):
            d = dataclasses.replace(d, effective=date.fromisoformat(filled["effective"]))
    return d


def _prior_filled(db: Session, d: sources.Doc) -> dict:
    """同一原件（名称、sha256 相同）最近一条通过的补全记录里补全的字段；没有返回空。"""
    if not d.sha256:
        return {}
    rows = db.scalars(select(KbReview.findings).join(KbVersion, KbVersion.id == KbReview.version_id)
                      .where(KbVersion.ref_document == d.title, KbReview.review_role == ROLE,
                             KbReview.decision == "approve").order_by(KbReview.id.desc()).limit(5))
    for f in rows:
        sf = (f or {}).get("source_fill") or {}
        if sf.get("sha256") == d.sha256:
            return dict(sf.get("filled") or {})
    return {}


def auto_ok(db: Session, v: KbVersion) -> bool:
    """#2156：核验全过的在审版本能不能不经人直接发布——抽检不通过退回人工的、已有人工审核意见的、条目已下线的留给人。"""
    return v.candidate_result != "returned" and not v.item.retired and not autopublish.human_touched(db, v)


# ---- 程序复核 ----

_DIGITS = "〇一二三四五六七八九"
_BRACKETS = str.maketrans("〔［[（【〕］]）】", "(((((）））））".replace("）", ")"))


_DASHES = re.compile(r"[‐-―−﹘﹣－]")
_CN_NO = re.compile(r"第([〇零一二三四五六七八九十百千]+)号")


def _unify(s: str) -> str:
    """#2059：全角字母数字、全角斜杠括号（NFKC）、各种横线、“第九十一号”与“第91号”视同一样，统一括号；空白保留。"""
    s = _DASHES.sub("-", unicodedata.normalize("NFKC", s))
    s = _CN_NO.sub(lambda m: f"第{n}号" if (n := sources.cn_int(m.group(1))) else m.group(0), s)
    return s.translate(_BRACKETS)


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", _unify(s))


def _cn(n: int) -> str:
    if n < 10:
        return _DIGITS[n]
    tens, ones = divmod(n, 10)
    return ("" if tens == 1 else _DIGITS[tens]) + "十" + (_DIGITS[ones] if ones else "")


def date_forms(x: date) -> list[str]:
    y, m, d = x.year, x.month, x.day
    cy = "".join(_DIGITS[int(c)] for c in str(y))
    return [f"{y}年{m}月{d}日", f"{y}年{m:02}月{d:02}日", f"{y}-{m:02}-{d:02}", f"{y}.{m}.{d}", f"{y}.{m:02}.{d:02}",
            f"{y}/{m}/{d}", f"{cy}年{_cn(m)}月{_cn(d)}日", f"{cy.replace('〇', '零')}年{_cn(m)}月{_cn(d)}日"]


_CODE_STD = re.compile(r"[A-Za-z].*\d+[-—–:]\d{4}$")


def plausible_code(value: str) -> bool:
    """文号形态（PR 1989 初审）：去空白后至少 5 个字、含数字，且以“号”结尾（发文字号、令号）或是带年份的标准号。"""
    n = _norm(value)
    return (len(n) >= 5 and bool(re.search(r"[\d〇一二三四五六七八九十]", n))
            and (n.endswith("号") or bool(_CODE_STD.search(n))))


def in_text(value: str, text: str) -> bool:
    """统一写法后逐字出现在原文里（中间空白、换行不计，数字与数字之间的除外），且两头不与原文的数字或字母连着（“-201”不算命中“-2019”）；
    原文里隔着空白或换行的不算连着（#2059：PDF 封面“GB/T 22239-2019”下一行是“1 范围”）。"""
    v = _norm(value)
    if not v:
        return False
    # 空白只许出现在非“数字连数字”处（“1 2”不算命中“12”）
    pat = "".join(re.escape(c) + ("" if c.isdigit() and n.isdigit() else r"\s*") for c, n in zip(v, v[1:]))
    pat += re.escape(v[-1])
    if v[0].isascii() and v[0].isalnum():
        pat = r"(?<![A-Za-z0-9])" + pat
    if v[-1].isascii() and v[-1].isalnum():
        pat += r"(?![A-Za-z0-9])"
    return re.search(pat, _unify(text)) is not None


CODE_CHECKS = {"empty": "Agent 没读出文号", "shape": "文号形态不对", "not_in_text": "文号原文里逐字找不到",
               "ok": "文号已核过", "law_version": "法律以通过日期代替文号",
               "program": "Agent 没读出、程序规则抽到并核过",
               "codeless": "无文号公开资料（Agent 答原文没有、程序复核过），标参考、不作现行依据"}
CODE_RULE = "b87"          # 文号口径版本：B87 之前的文号卡点记录 retry_code 可重排一次


def code_check(value: str, text: str) -> str:
    """文号卡在哪（#2065 第 3 条）：empty Agent 没读出 / shape 形态不对 / not_in_text 原文里找不到 / ok。只记类别。"""
    if not value.strip():
        return "empty"
    if not plausible_code(value):
        return "shape"
    return "ok" if in_text(value, text) else "not_in_text"


def law_version(d: sources.Doc, reply: dict, text: str) -> str:
    """法律原件不载主席令号（#1288 口径）：Agent 抄出的含“通过”的版本句在原文里定位得到，就用它作版本标识。"""
    from .prereview import is_law

    ver = str(reply.get("version") or "").strip()[:64]
    return ver if is_law(d.title) and "通过" in ver and in_text(ver, text) else ""


def date_in_text(x: date, text: str) -> bool:
    t = _norm(text)
    return any(_norm(f) in t for f in date_forms(x))


def _text(d: sources.Doc, data: bytes) -> str:
    return "\n".join(sources._lines(parse.parse(d.file, data)))


def _message(d: sources.Doc, failed: list[str], text: str) -> str:
    body = text if len(text) <= HEAD_CHARS + TAIL_CHARS else text[:HEAD_CHARS] + "\n……（中略）……\n" + text[-TAIL_CHARS:]
    return (f"# 下载清单\n名称：{d.title}　文号或标准号：{d.code or '（缺）'}　发布机关：{d.publisher or '（缺）'}　"
            f"施行日期：{d.effective or '（缺）'}　现行状态：{d.status}\n"
            f"核验没过：{'、'.join(sources.VERIFY_RULES[k] for k in failed)}\n\n# 原件正文\n{body}")


CONTACT_KINDS = frozenset({"email", "mobile"})
CONTACT_LABELS = frozenset({"电子邮箱", "手机号"})
CONTACT_PLACEHOLDER = {"email": "〔邮箱〕", "mobile": "〔手机号〕"}


def mask_contacts(text: str) -> tuple[str, dict[str, int]]:
    """#2317（负责人 12-28 本人同意，红线 3 知识区公开资料例外）：只用于 SRC 依据原文补全。原件 guard 命中的类别
    只有电子邮箱、手机号的，命中处换成占位符再发网关；有任何其他类别的原样返回（照旧整条卡在机密级）。
    换完须重检零命中，否则原样返回。返回 (发给模型的文本, 已脱敏类别 → 次数)，不含原文。"""
    from ..services import guard

    r = guard.check(text)
    if not r.blocked or {f.kind for f in r.findings} - CONTACT_KINDS:
        return text, {}
    parts: list[str] = []
    cur = 0
    for f in sorted(r.findings, key=lambda f: (f.start, -f.end)):
        if f.start < cur:                                # 重叠（手机号做邮箱前缀）：已被前一个占位符盖住
            cur = max(cur, f.end)
            continue
        parts += [text[cur:f.start], CONTACT_PLACEHOLDER[f.kind]]
        cur = f.end
    masked = "".join(parts) + text[cur:]
    if guard.check(masked).blocked:
        return text, {}
    return masked, r.counts()


def _ask(db: Session, d: sources.Doc, failed: list[str], text: str) -> tuple[str, dict, str]:
    """返回 (状态 ok / agent / confidential, Agent 返回, 模型)。"""
    try:
        doc = call.load(db, AGENT)
        r = call.call(db, AGENT, _message(d, failed, text), actor=AGENT, doc=doc, extra=OUTPUT_RULES,
                      parse=call.json_object, role="review")
    except call.AgentUnavailable:
        return "agent", {"note": "知识审核 Agent 未登记、已停用或 md 缺失"}, ""
    except gateway.BlockedError as e:
        return "confidential", {"guard": e.result.counts()}, ""
    except gateway.GatewayError:
        return "agent", {"note": "模型调用失败"}, ""
    except call.OutputInvalid as e:
        return "agent", {"note": "Agent 返回格式无法解析"}, e.completion.model
    if r.completion.demo:
        return "agent", {"note": "未接入模型（演示模式）"}, r.completion.model
    return "ok", r.data, r.completion.model


def check(d: sources.Doc, failed: list[str], reply: dict, text: str) -> tuple[sources.Doc, dict, list[str]]:
    """程序复核 Agent 的补全：返回 (补全后的清单行, 补全字段, 卡住的项)。"""
    filled: dict[str, str] = {}
    stuck: list[str] = []
    if reply.get("sure") is not True:
        stuck.append("agent")
    code = str(reply.get("code") or "").strip()[:100]
    if "code" in failed:
        # #2059：Agent 抄了文号却对不上（编的、抄错的）照旧转人工；只有 Agent 留空时才按采集清单同一程序规则
        # （doc_code，#1749）从标题、文件名、正文开头抽一次，再取法律版本兜底（Agent 抄的通过日期句 #2065，
        # 或程序从原文取“通过 / 修正”日期，#1288 同口径）
        from .prereview import is_law

        if code:
            if code_check(code, text) == "ok":
                filled["code"] = code
            else:
                stuck.append("code")
        elif code_check(cand := doc_code.extract_code(d.title, text, d.file), text) == "ok":
            filled["code"] = cand
        elif str(reply.get("version") or "").strip():
            # Agent 给了版本句：照 #2065 口径核，对不上照旧转人工
            if ver := law_version(d, reply, text):
                filled["version"] = ver
            else:
                stuck.append("code")
        elif is_law(d.title) and (ver := doc_code.law_version(text)):
            filled["version"] = ver
        else:
            stuck.append("code")       # B87：Agent 明确答 has_code=false 且必要条件齐的，下面改判无文号公开资料
    publisher = str(reply.get("publisher") or "").strip()[:100]
    if not d.publisher.strip() and in_text(publisher, text):
        filled["publisher"] = publisher
    try:
        eff = date.fromisoformat(str(reply.get("effective") or "")) if reply.get("effective") else None
    except ValueError:
        eff = None
    if eff is not None and date_in_text(eff, text) and eff <= date.today():
        filled["effective"] = eff.isoformat()
    try:
        pub = date.fromisoformat(str(reply.get("published") or "")) if reply.get("published") else None
    except ValueError:
        pub = None
    if not d.published.strip() and pub is not None and date_in_text(pub, text) and pub <= date.today():
        filled["published"] = pub.isoformat()
    if "code" in stuck and not code and "version" not in filled and reply.get("has_code") is False:
        # B87（12-12 决定）：不是“抽不到就放行”——Agent 须明确答原文没有文号，程序再按 codeless_ok 复核类别与必要条件
        cand = dataclasses.replace(d, code_exempt=True, publisher=filled.get("publisher", d.publisher),
                                   published=filled.get("published", d.published),
                                   effective=date.fromisoformat(filled["effective"]) if "effective" in filled
                                   else d.effective)
        if sources.codeless_ok(cand, text):
            stuck.remove("code")
            filled["code_exempt"] = "true"
    if "timely" in failed and ("effective" not in filled or reply.get("status") != "current"):
        stuck.append("timely")
    elif reply.get("status") == "repealed" and "timely" not in stuck:
        stuck.append("timely")                     # Agent 读到废止：清单写现行也是真例外
    if "ocr_confidence" in failed and reply.get("readable") is not True:
        stuck.append("ocr_confidence")
    out = dataclasses.replace(d, code=filled.get("code", d.code), publisher=filled.get("publisher", d.publisher),
                              version=filled.get("version", d.version), code_exempt=d.code_exempt or "code_exempt" in filled,
                              published=filled.get("published", d.published),
                              effective=date.fromisoformat(filled["effective"]) if "effective" in filled else d.effective)
    return out, filled, stuck


def _versions(db: Session, entries: list[sources.Entry],
              retry_code: bool = False) -> list[tuple[sources.Entry, KbVersion]]:
    """在审、还没有补全记录的版本；旧文号卡点记录（_stale_code）的也算，_write 就地更新旧记录（唯一约束）。"""
    out = []
    for e in entries:
        item = db.scalar(select(KbItem).where(KbItem.import_key == e.key))
        v = None if item is None else db.scalar(select(KbVersion).where(KbVersion.item_id == item.id)
                                                .order_by(KbVersion.version.desc()).limit(1))
        if v is not None and v.status == "in_review" and not _has_fill(db, v.id, retry_code=True):
            out.append((e, v))
    return out


def _skip(db: Session, d: sources.Doc, path: Path, failed: list[str], counts: dict, reason: str) -> dict:
    """#2106：原件在 worker 里不存在（no_file）、切出的条目对不上在审版本（no_target）也记一条审计，只记哈希不记原文。"""
    counts["skipped"], counts["reason"] = 1, reason
    log.warning("kb.source_fill 跳过：%s", reason)
    audit.record(db, actor=REVIEWER, action="kb.source_fill", result="allowed",
                 title_hash=hashlib.sha256(d.title.encode()).hexdigest()[:16],
                 path_hash=hashlib.sha256(str(path).encode()).hexdigest()[:16], rules=failed, filled=[],
                 stuck=[reason], model="", published=0, manual=0, sampled=0, skipped=1)
    return counts


def run(db: Session, payload: dict, ids: list[int] | None = None, sample_ids: list[int] | None = None) -> dict:
    """一份原件的 Agent 补全与程序复核；返回计数（published / manual / sampled / skipped）。
    ids / sample_ids：入库流水线（batch）同步调用时收集本份发布、抽中的版本，随本批一起评测、退化整批撤回、评测过了再排抽检。"""
    d, failed = _doc(payload["doc"]), [k for k in payload.get("failed", []) if k in sources.VERIFY_RULES]
    counts = {"published": 0, "manual": 0, "sampled": 0, "skipped": 0}
    path = Path(payload["path"])
    if not path.is_file():
        return _skip(db, d, path, failed, counts, "no_file")
    data = path.read_bytes()
    entries, rejected, _ = sources.split_doc(d, data)
    targets = _versions(db, entries, bool(payload.get("retry_code")))
    if not targets:
        return _skip(db, d, path, failed, counts, "no_target")
    text = _text(d, data)
    done: list[str] = []
    filled: dict[str, str] = {}
    carried: dict = {}                                 # 核验全过时沿用的上次补全字段：照记进 findings，prior 才接得上
    model = ""
    checked = ""
    has_code: bool | None = None
    guard_hits: dict[str, int] = {}
    masked: dict[str, int] = {}
    pre = precheck(text)                               # #2630 B：补全前整份来源一次机密级预检，命中整批标记
    if pre:
        stuck, guard_hits = ["confidential"], pre
        done.append(f"补全前整份来源机密级预检命中，同一原件 {len(targets)} 条整批标记，未发送给模型")
    elif d.sha256 and hashlib.sha256(data).hexdigest() != d.sha256:
        stuck = ["changed"]
    elif not failed:
        # #2156：回扫核到核验已全过（prior 回填或清单已补齐）却仍在审的：不交 Agent，程序再核一遍即走同一发布口径；
        # 抽检退回、已有人工意见、已下线的不动（auto_ok）
        targets = [(e, v) for e, v in targets if auto_ok(db, v)]
        if not targets:
            return _skip(db, d, path, failed, counts, "no_target")
        carried = _prior_filled(db, d)
        stuck = ["verify"] if sources.verify(d, data, entries, rejected) else []
        from ..project.quality import qualification_hits

        if any(qualification_hits(v.body) for _, v in targets):
            stuck.append("boundary")
        done.append("核验已全过（沿用上次补全或清单已补齐），不交 Agent")
        checked = "passed"
    elif not fillable(d, failed):
        stuck = ["verify"]
    else:
        sent, masked = mask_contacts(text)            # #2317：只含邮箱 / 手机号的原件脱敏后再补全
        if masked:
            done.append("原件电子邮箱、手机号已换成占位符再交 Agent")
        status, reply, model = _ask(db, d, failed, sent)
        if status != "ok":
            stuck = [status]
            guard_hits = reply.get("guard") or {}
            if reply.get("note"):
                done.append(str(reply["note"])[:100])
        else:
            done.append("已读原件正文")
            d2, filled, stuck = check(d, failed, reply, text)
            if "code" in failed:
                acode = str(reply.get("code") or "")[:100]
                checked = ("law_version" if "version" in filled else "codeless" if "code_exempt" in filled
                           else "program" if "code" in filled and not acode.strip()
                           else code_check(acode, text))
                if isinstance(reply.get("has_code"), bool):
                    has_code = reply["has_code"]
            from ..project.quality import qualification_hits

            if any(qualification_hits(v.body) for _, v in targets):
                stuck.append("boundary")
            if not stuck:
                e2, r2, _ = sources.split_doc(d2, data)
                left = [k for k in sources.verify(d2, data, e2, r2) if k != "ocr_confidence"]
                if left:
                    stuck.append("verify")
                else:
                    entries = {e.key: e for e in e2}
                    targets = [(entries[e.key], v) for e, v in targets if e.key in entries]
    paused = "" if stuck else available(db) or ("" if failed else autopublish.suspended(db))   # 核验全过的还看平台核验是否暂停
    if paused:
        stuck, done = ["paused"], done + [f"自动发布已暂停（{paused}）"]
    if filled:
        done.append("补全并在原文定位：" + "、".join(filled))
    findings = {"source_fill": {"filled": filled or carried, "stuck": stuck, "done": done, "rules": failed,
                                "sha256": d.sha256, "model": model, "code_check": checked, "code_rule": CODE_RULE,
                                "at": utcnow().isoformat(timespec="seconds")}}     # #2362：区分 #2343 之前的卡点
    if has_code is not None:                           # #2270：Agent 答原文有没有文号，只记真假，取分布用
        findings["source_fill"]["has_code"] = has_code
    if masked:                                         # #2317：只记已脱敏类别与次数，不记原文
        findings["source_fill"]["masked"] = masked
    if guard_hits:                                     # #2143：机密级卡点只记命中类别与次数，不记原文
        findings["source_fill"]["guard"] = guard_hits
    if pre:                                            # #2630 B：按来源整批标记（原件名称哈希），去向按来源合并提示
        findings["source_fill"].update(precheck=1, batch=len(targets), src=_src_hash(d.title))
    if stuck and temporary(findings):                  # #2117：临时卡点记第几次，重排满 FILL_RETRY 次后不再排
        findings["source_fill"]["attempt"] = 1 + max((_attempt(_record(db, v.id)) for _, v in targets), default=0)
    if stuck:
        comment = ("知识审核 Agent 补全依据原文元数据：" + ("；".join(done) or "未完成") + "；卡在："
                   + "、".join(STUCK[k] for k in stuck) + "，转人工审核")
        for _, v in targets:
            _write(db, v.id, "flag", comment[:1000], findings)
            counts["manual"] += 1
        db.commit()
    else:
        from .agent_review import sample_rate

        rate = sample_rate(db)

        for e, v in targets:
            if v.body.strip() != e.content.body.strip():
                counts["skipped"] += 1
                continue
            for k in COPY:
                val = getattr(e.content, k, None)
                if val is not None:
                    setattr(v, k, val)
            _write(db, v.id, "approve", (("知识审核 Agent 补全依据原文元数据，程序复核通过：" + "、".join(filled)) if failed
                                         else "依据原文核验已全过（沿用上次补全或清单已补齐），程序复核通过")[:1000], findings)
            v.auto_review = autopublish.AGENT
            if payload.get("batch"):
                v.batch_key = payload["batch"]
            if secrets.SystemRandom().random() < rate:
                v.sample_state = "pending"
                counts["sampled"] += 1
                if sample_ids is not None:
                    sample_ids.append(v.id)
            db.commit()
            if ids is not None:
                ids.append(v.id)
            if candidate.enabled() and not payload.get("batch"):
                candidate.stage(db, v, REVIEWER)
            else:
                rv.publish(db, v)
            counts["published"] += 1
        if not counts["published"] and counts["skipped"]:
            stuck = ["no_target"]                      # #2156：在审条目正文全对不上原件重切的按空转记，STALL_DAYS 天内不再排
    audit.record(db, actor=REVIEWER, action="kb.source_fill", result="allowed",
                 title_hash=_src_hash(d.title), rules=failed, filled=sorted(filled),
                 stuck=stuck, model=model, published=counts["published"], manual=counts["manual"],
                 sampled=counts["sampled"], skipped=counts["skipped"], guard=guard_hits, precheck=bool(pre),
                 batch=len(targets))
    return counts


def _src_hash(title: str) -> str:
    return hashlib.sha256(title.encode()).hexdigest()[:16]


def precheck(text: str) -> dict[str, int]:
    """#2630 B：整份来源（原件全文）一次机密级检测；只含电子邮箱、手机号的不算（#2317 补全时脱敏），
    返回命中类别 → 次数（不含原文），没命中为空。"""
    from ..services import guard

    r = guard.check(text)
    if not r.blocked or not {f.kind for f in r.findings} - CONTACT_KINDS:
        return {}
    return r.counts()


def backlog(db: Session) -> list[KbVersion]:
    """积压回扫（issue 1986 第 3 条）：在审、适用知识审核 Agent（agent_review.eligible / advisory）却没有 Agent 审核记录的版本
    （#2506：依据原文的平台初审记录不算，白名单内的 SRC 由此补排）。"""
    from . import agent_review

    out = []
    for v in db.scalars(select(KbVersion).where(KbVersion.status == "in_review").order_by(KbVersion.id)):
        if (agent_review.eligible(v) or agent_review.advisory(v)) and not agent_review.reviewed(v):   # #2506 平台初审不算
            out.append(v)
    return out


@jobs.handler(JOB, with_db=True, model=True)
def _job(db: Session, payload: dict, ctx: jobs.JobContext) -> None:
    run(db, payload)


# ---- SRC 积压回扫（issue 2027）：不重跑清单入库，按清单找在审、没有补全记录的版本排 kb.source_fill ----

SKIP_REASONS = {"no_manifest": "清单里找不到这份原件（按名称、原网址）", "missing": "原件文件不存在", "parse": "原件解析失败", "no_review": "没有在审版本",
                "done": "在审版本都已有补全记录", "passed": "核验已全过、留给人工（抽检退回或已有人工意见；#2156 起其余直接排队发布）",
                "sha256": "原件 sha256 与清单不一致或清单没写", "official_source": "原网址不在官方白名单",
                "complete": "没有切出条款", "continuous": "条号不连续（疑似漏切）", "status": "清单写的不是“现行”",
                "unregistered": "回传批次里网址没有对上正式来源", "batch": "回传批次清单读不出",
                "error": "解析或核对出错（错误类型见 worker 日志）", "queued": "已在补全队列里（排过还没跑完）",
                "stalled": "近 7 天补全空转过（原件不存在或条目对不上在审版本），先查路径映射",
                "no_root": "下载目录下读不到任何下载清单（KB_DOWNLOADS_DIR 没挂上或资料仓没拉到部署机），整轮未回扫"}


@dataclasses.dataclass
class Backfill:
    queue: list[tuple[sources.Doc, Path, list[str], int]] = dataclasses.field(default_factory=list)
    done: int = 0                                  # 已有补全记录的在审版本条数
    reasons: dict[str, int] = dataclasses.field(default_factory=dict)   # 不交 Agent 的份数，按原因
    left: dict[str, int] = dataclasses.field(default_factory=dict)      # 库内回扫（#2059）：不交 Agent 的在审条数，按原因
    cursor: str = ""                               # #2106 库内分段回扫：还有下一段时是本段最后一份的名称
    marks: dict[int, str] = dataclasses.field(default_factory=dict)     # #2268 库内回扫：不交 Agent 的版本 → 原因
    touched: set[int] = dataclasses.field(default_factory=set)          # _judge 切出的条款对上的在审版本
    todo: dict[str, list[int]] = dataclasses.field(default_factory=dict)   # 进 queue 的原件名称 → 待补全版本
    rematched: int = 0                             # #2362：名称原样对不上、按规范化名称等兜底对上的在审条数

    def skip(self, key: str, n: int = 1) -> None:
        self.reasons[key] = self.reasons.get(key, 0) + n

    def merge(self, other: Backfill) -> None:
        self.queue += other.queue
        self.done += other.done
        for k, n in other.reasons.items():
            self.skip(k, n)
        for k, n in other.left.items():
            self.left[k] = self.left.get(k, 0) + n
        self.marks.update(other.marks)
        self.touched |= other.touched
        self.todo.update(other.todo)
        self.rematched += other.rematched


def _reason(d: sources.Doc, failed: list[str]) -> str:
    if not failed:
        return "passed"
    for k in ("sha256", "official_source", "complete", "continuous"):
        if k in failed:
            return k
    return "status"


def _stale_code(findings: dict | None) -> bool:
    """旧口径的文号卡点记录 retry_code 时可重排一次：#2065 之前没记 code_check（分不清切条还是 Agent 检索问题），
    B87 之前没记 code_rule（无文号公开资料放行前卡住的）；重跑后记了 code_rule，不再重排。"""
    sf = (findings or {}).get("source_fill") or {}
    return "code" in (sf.get("stuck") or []) and ("code_check" not in sf or sf.get("code_rule") != CODE_RULE)


def temporary(findings: dict | None) -> bool:
    """#2117：补全记录是不是临时卡点——自动发布暂停，或模型不可用类（未登记、调用失败、格式解析不了、演示模式）。
    Agent 自己判“拿不准”（sure 不是 true）不算临时，照旧转人工。"""
    sf = (findings or {}).get("source_fill") or {}
    stuck = list(sf.get("stuck") or [])
    if stuck == ["paused"]:
        return True
    return stuck == ["agent"] and any(n in TEMP_NOTES for n in sf.get("done") or [])


def _attempt(findings: dict | None) -> int:
    """临时卡点已试了几次（旧记录没记按 1 次）；不是临时卡点为 0。"""
    return int(((findings or {}).get("source_fill") or {}).get("attempt") or 1) if temporary(findings) else 0


def _requeued(findings: dict | None) -> bool:
    """#2152：机密级卡点经现行 guard 重检未命中、已放回补全队列（下一次补全覆盖记录后去掉标记）。"""
    return bool(((findings or {}).get("source_fill") or {}).get("requeue"))


def skipped(findings: dict | None) -> bool:
    """#2268：积压回扫写的跳过记录（没交 Agent，只记原因）；不算已处理，回扫照扫，补全时覆盖。"""
    return bool(((findings or {}).get("source_fill") or {}).get("skip"))


def done_rows(rows: list[dict | None], retry_code: bool) -> bool:
    """#2117：一个版本的 agent_fill 记录算不算“已处理”：通过或永久卡点，或临时卡点已重排满 FILL_RETRY 次。
    #2152：重检放回的不算已处理，回扫会重排。#2268：跳过记录不算已处理。"""
    return any(False if _requeued(f) or skipped(f) else _attempt(f) > FILL_RETRY if temporary(f)
               else not (retry_code and _stale_code(f)) for f in rows)


def _rows(db: Session, version_id: int) -> list[dict | None]:
    return list(db.scalars(select(KbReview.findings).where(KbReview.version_id == version_id,
                                                           KbReview.review_role == ROLE).order_by(KbReview.id)))


def _record(db: Session, version_id: int) -> dict | None:
    rows = _rows(db, version_id)
    return rows[-1] if rows else None


def _write(db: Session, version_id: int, decision: str, comment: str, findings: dict) -> None:
    """每个版本只有一条 agent_fill 记录（kb_reviews 唯一约束）：重排后覆盖上一次的结论。"""
    from ..core.db import utcnow

    r = db.scalar(select(KbReview).where(KbReview.version_id == version_id, KbReview.reviewer == REVIEWER,
                                         KbReview.review_role == ROLE))
    if r is None:
        db.add(KbReview(version_id=version_id, reviewer=REVIEWER, review_role=ROLE, decision=decision,
                        comment=comment, findings=findings))
    else:
        r.decision, r.comment, r.findings, r.created_at = decision, comment, findings, utcnow()


SETTLED = ("code", "version", "code_exempt")    # #2298：补全通过时补了其中一项即算这份原件的文号已核定


def code_only(findings: dict | None) -> bool:
    """补全记录只卡在文号一项（文号与资质用语同卡的仍留人工，不按原件放行）。"""
    return (((findings or {}).get("source_fill") or {}).get("stuck") or []) == ["code"]


def settled_docs(db: Session, title: str | None = None) -> set[tuple[str, str]]:
    """#2298 N10：文号已核定的原件（名称、sha256）——同一原件有补全通过的记录且补了文号、法律版本或无文号归类
    （无文号归类本就按这份原件的 codeless_ok 复核过，放行范围不扩大）。title 给定时只查这一份。"""
    q = (select(KbVersion.ref_document, KbReview.findings).join(KbVersion, KbVersion.id == KbReview.version_id)
         .where(KbReview.review_role == ROLE, KbReview.decision == "approve"))
    if title is not None:
        q = q.where(KbVersion.ref_document == title)
    out: set[tuple[str, str]] = set()
    for ref, f in db.execute(q):
        sf = (f or {}).get("source_fill") or {}
        if sf.get("sha256") and any((sf.get("filled") or {}).get(k) for k in SETTLED):
            out.add((ref or "", str(sf["sha256"])))
    return out


def released(ref: str | None, findings: dict | None, settled: set[tuple[str, str]]) -> bool:
    """#2298：只卡文号的补全记录，且同一原件文号已核定——不算已处理，回扫时随整份原件一起放行。"""
    sha = str(((findings or {}).get("source_fill") or {}).get("sha256") or "")
    return code_only(findings) and bool(sha) and (ref or "", sha) in settled


def _done_ids(db: Session, retry_code: bool) -> set[int]:
    by: dict[int, list] = defaultdict(list)
    for vid, f in db.execute(select(KbReview.version_id, KbReview.findings).where(KbReview.review_role == ROLE)
                             .order_by(KbReview.id)):
        by[vid].append(f)
    done = {vid for vid, rows in by.items() if done_rows(rows, retry_code)}
    stuck = {vid for vid in done if code_only(by[vid][-1])}
    if stuck:
        settled = settled_docs(db)
        refs = dict(db.execute(select(KbVersion.id, KbVersion.ref_document).where(KbVersion.id.in_(stuck))).all())
        done -= {vid for vid in stuck if released(refs.get(vid), by[vid][-1], settled)}
    return done


def _has_fill(db: Session, version_id: int, retry_code: bool) -> bool:
    rows = _rows(db, version_id)
    if not done_rows(rows, retry_code):
        return False
    if not code_only(rows[-1]):
        return True
    ref = db.scalar(select(KbVersion.ref_document).where(KbVersion.id == version_id))
    return not released(ref, rows[-1], settled_docs(db, ref or ""))


def _judge(db: Session, out: Backfill, d: sources.Doc, f: Path, retry_code: bool = False) -> None:
    """一份原件按 kb-source-publish 同一口径（prior 回填 → 切条 → sources.verify）核一遍，进 queue 或记不适用原因。"""
    if not f.is_file():
        out.skip("missing")
        return
    data = f.read_bytes()
    d = prior(db, d)
    try:
        entries, rejected, _ = sources.split_doc(d, data)
    except parse.ParseError:
        out.skip("parse")
        return
    pending = 0
    filled = 0
    todo: list[KbVersion] = []
    for e in entries:
        item = db.scalar(select(KbItem).where(KbItem.import_key == e.key))
        v = None if item is None else db.scalar(select(KbVersion).where(KbVersion.item_id == item.id)
                                                .order_by(KbVersion.version.desc()).limit(1))
        if v is None or v.status != "in_review":
            continue
        out.touched.add(v.id)
        has = _has_fill(db, v.id, retry_code)
        filled, pending = filled + has, pending + (not has)
        if not has:
            todo.append(v)
    out.done += filled
    if not pending:
        out.skip("done" if filled else "no_review")
        return
    failed = sources.verify(d, data, entries, rejected)
    # #2156：核验已全过（failed 为空）却仍在审的也排——以前只记原因 passed，没有任何环节去发布；留给人的（auto_ok）不算
    if not failed:
        pending = sum(1 for v in todo if auto_ok(db, v))
    if pending and (not failed or (fillable(d, failed)
                                   and not (d.sha256 and hashlib.sha256(data).hexdigest() != d.sha256))):
        out.queue.append((d, f, failed, pending))
        out.todo[d.title] = [v.id for v in todo]
    else:
        out.skip(_reason(d, failed))


def _judge_safe(db: Session, out: Backfill, d: sources.Doc, f: Path, retry_code: bool = False) -> None:
    """#2106：一份原件解析或核对抛了意外异常（pdfminer 等）记“出错”，回扫照常往下走；日志只记错误类型。"""
    try:
        _judge(db, out, d, f, retry_code)
    except Exception as e:  # noqa: BLE001
        db.rollback()
        log.warning("SRC 积压回扫核对一份原件出错：%s", type(e).__name__)
        out.skip("error")


def src_backlog(db: Session, manifest: Path, src_dir: Path, retry_code: bool = False,
                limit: int | None = None) -> Backfill:
    """只读：清单里每份原件按 kb-source-publish 同一口径核一遍（_judge），
    在审版本里有没有 agent_fill 记录的、核验没过的规则全在 FILLABLE（且清单写现行）的才进 queue。
    retry_code：只有旧文号卡点记录（_stale_code）的版本也算没补过。
    #2106：先按库里在审 SRC 的依据文件名预筛，没有待补全在审版本的原件不解析（免得整份文字识别），
    limit：排够这么多份就停止往下核（--limit 前置到扫描）。"""
    out = Backfill()
    docs, _ = sources.read_manifest(manifest.read_bytes())
    pending, filled = _title_counts(db, retry_code)
    for d in docs:
        if limit is not None and len(out.queue) >= max(limit, 0):
            break
        t = d.title[:200]
        if t not in pending:
            out.done += filled.get(t, 0)
            out.skip("done" if t in filled else "no_review")
            continue
        _judge_safe(db, out, d, src_dir / d.file, retry_code)
    return out


def _title_counts(db: Session, retry_code: bool = False) -> tuple[dict[str, int], dict[str, int]]:
    """在审 SRC 版本按依据文件名：(没有补全记录的条数, 已有补全记录的条数)。"""
    filled_ids = _done_ids(db, retry_code)
    pending: dict[str, int] = defaultdict(int)
    filled: dict[str, int] = defaultdict(int)
    for vid, t in db.execute(select(KbVersion.id, KbVersion.ref_document).join(KbItem, KbItem.id == KbVersion.item_id)
                             .where(KbVersion.status == "in_review", KbItem.doc_type == "SRC")):
        (filled if vid in filled_ids else pending)[(t or "")[:200]] += 1
    return dict(pending), dict(filled)


_URL = re.compile(r"https?://\S+")


Cand = tuple[sources.Doc, list[Path]]


def _manifests(root: Path) -> tuple[dict[str, list[Cand]], dict[str, list[Cand]]]:
    """下载目录下所有清单（*.csv，读不成清单的跳过）里的原件，按名称（前 200 字，与 ref_document 同口径）和原网址索引。
    原件路径先看清单同目录，再看下载目录下同名文件（清单与原件常分放两处，#2027 回报）。"""
    files: dict[str, list[Path]] = defaultdict(list)
    manifests: list[Path] = []
    for f in sorted(root.rglob("*")):
        if f.is_file():
            (manifests if f.suffix.lower() == ".csv" else files[f.name]).append(f)
    by_title: dict[str, list[Cand]] = defaultdict(list)
    by_url: dict[str, list[Cand]] = defaultdict(list)
    for m in manifests:
        try:
            docs, _ = sources.read_manifest(m.read_bytes())
        except (UnicodeDecodeError, ValueError, KeyError, csv.Error):
            continue
        for d in docs:
            near = m.parent / d.file
            c = (d, [near] if near.is_file() else files.get(Path(d.file).name, []))
            by_title[d.title[:200]].append(c)
            if d.url:
                by_url[d.url].append(c)
    return by_title, by_url


def _pick(cands: list[Cand]) -> tuple[sources.Doc, Path]:
    """同一份原件出现在几份清单、几处目录：优先原件 sha256 与清单一致的，其次原件在的。"""
    best: tuple[int, sources.Doc, Path] | None = None
    for d, paths in cands:
        for f in paths:
            rank = 0 if d.sha256 and hashlib.sha256(f.read_bytes()).hexdigest() == d.sha256 else 1
            if best is None or rank < best[0]:
                best = (rank, d, f)
            if rank == 0:
                return d, f
    if best is not None:
        return best[1], best[2]
    d = cands[0][0]
    return d, Path(d.file)                         # 哪都找不到：交 _judge 记“原件文件不存在”


MATCH_V = 2      # #2362：清单比对口径版本；跳过记录 no_manifest 低于此版本的，定去向时排回扫按新口径重比
_EXT = re.compile(r"\.(pdf|docx?|wps|ofd|html?|txt|xlsx?|zip)$", re.I)
_PUNCT = re.compile(r"[\s《》〈〉<>()（）\[\]【】“”\"'‘’_\-—–·・.,，、:：;；!！?？/\\]+")


def norm_title(t: str) -> str:
    """#2362：名称规范化（全半角、空白、书名号括号与标点、文件扩展名、大小写不计）。"""
    s = unicodedata.normalize("NFKC", t or "").strip()
    return _PUNCT.sub("", _EXT.sub("", s)).lower()[:200]


def norm_url(u: str) -> str:
    """#2362：网址规范化——去掉协议、www.、参数与锚点、末尾斜杠，主机名小写。"""
    from urllib.parse import urlsplit

    try:
        p = urlsplit((u or "").strip())
    except ValueError:
        return ""
    host = p.netloc.lower().removeprefix("www.")
    return f"{host}{p.path.rstrip('/')}" if host else ""


def norm_code(c: str) -> str:
    """#2362：文号、标准号规范化（全半角、空白、各种横线不计，大写）。"""
    s = unicodedata.normalize("NFKC", c or "").upper()
    return re.sub(r"[\s\-—–_/]+", "", s)


def _fill_shas(db: Session) -> dict[str, set[str]]:
    """#2362：依据文件名 → 以往补全记录里核过的原件 sha256（同一原件其他条款补过的）。"""
    out: dict[str, set[str]] = defaultdict(set)
    for ref, f in db.execute(select(KbVersion.ref_document, KbReview.findings)
                             .join(KbReview, KbReview.version_id == KbVersion.id).where(KbReview.review_role == ROLE)):
        sha = str(((f or {}).get("source_fill") or {}).get("sha256") or "")
        if sha:
            out[ref or ""].add(sha)
    return out


def _rematch(groups: dict[str, list[KbVersion]], by_title: dict[str, list[Cand]],
             shas: dict[str, set[str]]) -> dict[str, list[Cand]]:
    """#2362：名称原样对不上的，依次按规范化名称、规范化网址、文号或标准号、原件 sha256 对清单，
    只在一对一时用（库里只有这一份用这个键、清单里这个键也只对应一个名称），对不上的不返回。"""
    cands = [c for cs in by_title.values() for c in cs]
    ways = (
        (lambda t, vs: {norm_title(t)}, lambda d: {norm_title(d.title)}),
        (lambda t, vs: {norm_url(m.group(0)) for v in vs if (m := _URL.search(v.source_detail or ""))},
         lambda d: {norm_url(d.url)}),
        (lambda t, vs: {norm_code(v.ref_code or "") for v in vs}, lambda d: {norm_code(d.code)}),
        (lambda t, vs: set(shas.get(t, ())), lambda d: {d.sha256}),
    )
    out: dict[str, list[Cand]] = {}
    todo = {t for t in groups if t[:200] not in by_title}
    for lib_keys, doc_keys in ways:
        index: dict[str, list[Cand]] = defaultdict(list)
        for c in cands:
            for k in doc_keys(c[0]) - {""}:
                index[k].append(c)
        keys = {t: lib_keys(t, groups[t]) - {""} for t in todo}
        owners: dict[str, int] = defaultdict(int)
        for ks in keys.values():
            for k in ks:
                owners[k] += 1
        for t in sorted(todo):
            if len(keys[t]) != 1:
                continue
            k = next(iter(keys[t]))
            hit = index.get(k, [])
            if hit and owners[k] == 1 and len({d.title for d, _ in hit}) == 1:
                out[t] = hit
        todo -= set(out)
    return out


def src_backlog_db(db: Session, root: Path, retry_code: bool = False, after: str | None = None,
                   size: int | None = None) -> Backfill:
    """#2059：不依赖指定清单，从库里出发——在审、没有 agent_fill 记录的 SRC 版本按依据文件名（ref_document）归份，
    到下载目录下所有清单里按名称、再按来源说明里的原网址找原件，再按 _judge 同一口径核。
    找不到清单的记“清单里找不到这份原件”，left 按原因记条数，便于判断积压卡在哪。
    #2106 分段：按名称排序，只看名称大于 after 的，最多 size 份；后面还有时 cursor 记本段最后一份的名称。"""
    out = Backfill()
    filled_ids = _done_ids(db, retry_code)
    groups: dict[str, list[KbVersion]] = defaultdict(list)
    for v in db.scalars(select(KbVersion).join(KbItem, KbItem.id == KbVersion.item_id)
                        .where(KbVersion.status == "in_review", KbItem.doc_type == "SRC").order_by(KbVersion.id)):
        if v.id not in filled_ids:
            groups[v.ref_document].append(v)
    by_title, by_url = _manifests(root) if root.is_dir() else ({}, {})
    if not by_title and groups:
        # #2345：整个下载目录读不到一份清单是部署配置问题（KB_DOWNLOADS_DIR 没挂上、资料仓没拉到部署机），
        # 不逐条记“清单里找不到”——否则全部在审 SRC 进重采、等不到下发包；整轮只记 no_root，由 _queue 记出错审计
        out.skip("no_root")
        out.left["no_root"] = sum(len(vs) for vs in groups.values())
        log.error("SRC 积压回扫：下载目录下读不到任何下载清单，%d 条在审未回扫（查 KB_DOWNLOADS_DIR 挂载）",
                  out.left["no_root"])
        return out
    urls = {t: {m.group(0) for v in vs if (m := _URL.search(v.source_detail or ""))} for t, vs in groups.items()}
    owners: dict[str, int] = defaultdict(int)
    for us in urls.values():
        for u in us:
            owners[u] += 1
    rematched = _rematch(groups, by_title, _fill_shas(db))
    titles = sorted(t for t in groups if after is None or t > after)
    if size is not None and len(titles) > size:
        titles = titles[:size]
        out.cursor = titles[-1]
    for title in titles:
        vs = groups[title]
        cands = by_title.get(title[:200]) or []
        if not cands and len(urls[title]) == 1:
            # 按原网址找只在一对一时用：库里只有这一份用这个网址、清单里这个网址也只对应一个名称
            u = next(iter(urls[title]))
            hit = by_url.get(u, [])
            if owners[u] == 1 and len({d.title for d, _ in hit}) == 1:
                cands = hit
        if not cands and title in rematched:
            cands = rematched[title]
            out.rematched += len(vs)
        if not cands:
            out.skip("no_manifest")
            out.left["no_manifest"] = out.left.get("no_manifest", 0) + len(vs)
            out.marks.update((v.id, "no_manifest") for v in vs)
            continue
        d, f = _pick(cands)
        if d.title[:200] != title:                 # 按原网址找到、清单名称改过：按库里的名称切，key 才对得上
            d = dataclasses.replace(d, title=title)
        before = dict(out.reasons)
        _judge_safe(db, out, d, f, retry_code)
        why = ""
        for k, n in out.reasons.items():
            if n != before.get(k, 0):
                out.left[k] = out.left.get(k, 0) + len(vs)
                why = k
        _mark(out, vs, why)
    return out


def _mark(out: Backfill, vs: list[KbVersion], why: str) -> None:
    """#2268 N1：一份原件不交 Agent 时，它名下每个在审版本记下原因（原件类问题整份记；切出的条款对不上的记 no_target）。
    已有补全记录、留给人工（passed）的不记；进 queue 的由补全任务写记录。"""
    if why in STUCK:
        out.marks.update((v.id, why) for v in vs)
        return
    out.marks.update((v.id, "no_target") for v in vs if v.id not in out.touched)


def ingest_backlog(db: Session, root: Path, retry_code: bool = False) -> Backfill:
    """#2065：入库流水线（kb-ingest-run）的清单 CSV 只写在临时目录，下载目录里没有。按 KB_INGEST_DIR 下每个回传批次
    （manifest.json + 原件）用 gap_pool.publish_manifest 同一口径重建清单（不再跑采集初筛：被初筛丢掉的没有在审版本，
    自然计入“没有在审版本”），再走 src_backlog；原件就留在批次目录里，白名单、sha256 照样核。"""
    out = Backfill()
    for bd in ingest_batches(root):
        out.merge(ingest_batch(db, bd, retry_code))
    return out


def ingest_batches(root: Path) -> list[Path]:
    from .acquisition import RETURN_MANIFEST

    return sorted(p for p in root.iterdir() if p.is_dir() and (p / RETURN_MANIFEST).is_file())


def ingest_batch(db: Session, bd: Path, retry_code: bool = False, limit: int | None = None) -> Backfill:
    """一个回传批次（#2106：每个批次一个后台回扫任务）。"""
    import tempfile

    from . import gap_pool

    out = Backfill()
    try:
        text, unmatched = gap_pool.publish_manifest(db, bd, screen=False)
    except (ValueError, KeyError, TypeError, OSError):
        out.skip("batch")
        return out
    except Exception as e:  # noqa: BLE001
        db.rollback()
        log.warning("SRC 积压回扫重建批次清单出错：%s", type(e).__name__)
        out.skip("error")
        return out
    if unmatched:
        out.skip("unregistered", len(unmatched))
    with tempfile.TemporaryDirectory() as tmp:
        m = Path(tmp) / "manifest.csv"
        m.write_text(text, encoding="utf-8")
        out.merge(src_backlog(db, m, bd, retry_code, limit))
    return out


def pending_titles(db: Session) -> set[str]:
    """#2106：排队中、执行中的 kb.source_fill 的原件名称；回扫重跑、任务重试都不重复排。"""
    out = set()
    for p in db.scalars(select(Job.payload).where(Job.kind == JOB, Job.status.in_((jobs.QUEUED, jobs.RUNNING)))):
        try:
            out.add(str((json.loads(p).get("doc") or {}).get("title") or ""))
        except (ValueError, AttributeError):
            continue
    return out


STALL_DAYS = 7                                     # #2115：no_file / no_target 空转过的原件，这么多天内回扫不再排
STALL_BATCHES = 20                                 # #2115：连续这么多次补全既没发布也没转人工，告警
ERROR_ACTION = "kb.source_fill_error"


def _stalled_titles(db: Session, titles: list[str]) -> set[str]:
    """近 STALL_DAYS 天里被 _skip 记过 no_file / no_target 的名称（按审计里的 title_hash 比，不碰原文）。"""
    days = int(os.environ.get("KB_SOURCE_FILL_STALL_DAYS", STALL_DAYS))    # 设 0 即不排除，原件补齐后可立即重排
    if days <= 0:
        return set()
    since = utcnow() - timedelta(days=days)
    hashes = {hashlib.sha256(t.encode()).hexdigest()[:16]: t for t in titles}
    out: set[str] = set()
    for detail in db.scalars(select(AuditLog.detail).where(AuditLog.action == "kb.source_fill", AuditLog.at >= since)):
        try:
            x = json.loads(detail or "{}")
        except ValueError:
            continue
        if x.get("title_hash") in hashes and set(x.get("stuck") or []) & {"no_file", "no_target"}:
            out.add(hashes[x["title_hash"]])
    return out


def stall(db: Session, n: int = STALL_BATCHES) -> bool:
    """#2115：最近 n 条补全审计全是 published=0 且 manual=0（空转或跳过），返回 True。"""
    rows = list(db.scalars(select(AuditLog.detail).where(AuditLog.action == "kb.source_fill")
                           .order_by(AuditLog.id.desc()).limit(n)))
    if len(rows) < n:
        return False
    for detail in rows:
        try:
            x = json.loads(detail or "{}")
        except ValueError:
            return False
        if x.get("published") or x.get("manual"):
            return False
    return True


def progress(db: Session, hours: int = 24) -> dict[str, int]:
    """#2156：近 hours 小时进候选、发布的版本数（按 candidate_since / published_at）。自动发布是就地改状态，
    不新增 kb_versions 行；created 只是新建行数，为 0 不代表没发布。"""
    since = utcnow() - timedelta(hours=hours)
    return {k: db.scalar(select(func.count()).select_from(KbVersion).where(col >= since)) or 0
            for k, col in (("candidate", KbVersion.candidate_since), ("published", KbVersion.published_at),
                           ("created", KbVersion.created_at))}


def recent_errors(db: Session, hours: int = 24) -> int:
    """#2115：近 hours 小时回扫解析或核对出错的份数（kb.source_fill_error 审计）。"""
    since = utcnow() - timedelta(hours=hours)
    n = 0
    for detail in db.scalars(select(AuditLog.detail).where(AuditLog.action == ERROR_ACTION, AuditLog.at >= since)):
        try:
            n += int(json.loads(detail or "{}").get("count", 0))
        except ValueError:
            continue
    return n


def _queue(db: Session, r: Backfill, operator: str, limit: int | None, dry_run: bool, scope: str = "",
           retry_code: bool = False) -> Backfill:
    if r.queue:
        busy = pending_titles(db)
        keep = [q for q in r.queue if q[0].title not in busy]
        if len(keep) < len(r.queue):
            r.skip("queued", len(r.queue) - len(keep))
        r.queue = keep
        stalled = _stalled_titles(db, [q[0].title for q in r.queue])
        for q in r.queue:
            if q[0].title in stalled:
                r.marks.update((i, "no_file") for i in r.todo.get(q[0].title, []))
        keep = [q for q in r.queue if q[0].title not in stalled]
        if len(keep) < len(r.queue):
            r.skip("stalled", len(r.queue) - len(keep))
        r.queue = keep
    if r.queue:                                    # #2106：原件在本进程（worker）里不存在的不排，计“原件文件不存在”
        keep = [q for q in r.queue if Path(q[1]).is_file()]
        for q in r.queue:
            if not Path(q[1]).is_file():
                r.marks.update((i, "missing") for i in r.todo.get(q[0].title, []))
        if len(keep) < len(r.queue):
            r.skip("missing", len(r.queue) - len(keep))
            log.warning("SRC 积压回扫：%d 份原件在 worker 里不存在，未排补全", len(r.queue) - len(keep))
        r.queue = keep
    if limit is not None:
        r.queue = r.queue[:max(limit, 0)]
    if not dry_run:
        for d, f, failed, _ in r.queue:
            enqueue(db, operator, d, f, failed, retry_code=retry_code)
        write_skips(db, r.marks)
        if r.reasons.get("no_root"):                  # #2345：配置问题整轮未回扫，进出错计数（recent_errors）
            audit.record(db, actor=operator, action=ERROR_ACTION, result="denied", count=r.reasons["no_root"],
                         reason="no_root", scope=scope)
        if r.reasons.get("error"):
            log.warning("SRC 积压回扫 %s：%d 份原件解析或核对出错，未排补全", scope or "-", r.reasons["error"])
            audit.record(db, actor=operator, action=ERROR_ACTION, result="denied", count=r.reasons["error"], scope=scope)
        audit.record(db, actor=operator, action="kb.source_fill_backfill", result="allowed", queued=len(r.queue),
                     versions=sum(n for *_, n in r.queue), done=r.done, reasons=r.reasons, left=r.left, rematched=r.rematched, scope=scope,
                     passed=sum(1 for q in r.queue if not q[2]))
    return r


def write_skips(db: Session, marks: dict[int, str]) -> int:
    """#2268 N1：回扫不交 Agent 的版本逐条写跳过记录（decision=flag，findings.source_fill 记 stuck=[原因]、skip=True），
    定去向按卡点分到重采（原件类）或人工，不再一律算“Agent 补全”。已有非跳过补全记录的不覆盖（补全结论优先）；
    已排进补全队列（排过还没跑完）的不写，由补全任务写。只记原因键，不记原文。返回写了几条。"""
    if not marks:
        return 0
    ids = list(marks)
    old: dict[int, list[dict | None]] = defaultdict(list)
    for vid, f in db.execute(select(KbReview.version_id, KbReview.findings)
                             .where(KbReview.review_role == ROLE, KbReview.version_id.in_(ids))):
        old[vid].append(f)
    busy = pending_titles(db)
    refs = dict(db.execute(select(KbVersion.id, KbVersion.ref_document).where(KbVersion.id.in_(ids))).all())
    n = 0
    for vid, why in marks.items():
        if any(not skipped(f) for f in old.get(vid, [])) or (refs.get(vid) or "") in busy:
            continue
        label = STUCK.get(why, why)
        sf = {"stuck": [why], "skip": True, "done": [f"积压回扫未交 Agent：{label}"],
              "at": utcnow().isoformat(timespec="seconds")}
        if why == "no_manifest":
            sf["match"] = MATCH_V                      # #2362：按新口径比过仍对不上，定去向可直接驳回回流
        _write(db, vid, "flag", f"积压回扫未交 Agent：{label}", {"source_fill": sf})
        n += 1
    return n


def backfill_payload(mode: str, operator: str, *, path: str = "", src_dir: str = "", limit: int | None = None,
                     retry_code: bool = False, after: str | None = None) -> dict:
    """mode：ingest（path=一个回传批次目录）、manifest（path=清单，src_dir=原件目录）、db（src_dir=下载目录根，after=游标）。"""
    return {"mode": mode, "path": path, "dir": src_dir, "operator": operator, "limit": limit,
            "retry_code": retry_code, "after": after}


def enqueue_backfill(db: Session, payload: dict) -> int | None:
    return jobs.enqueue(db, BACKFILL_JOB, payload, created_by=payload["operator"], max_attempts=2)


@jobs.handler(BACKFILL_JOB, with_db=True)
def _backfill_job(db: Session, payload: dict, ctx: jobs.JobContext | None) -> None:
    """#2106：一个回传批次 / 一份清单 / 库内一段，核完即排 kb.source_fill 并记一条审计；库内回扫有下一段就续排。"""
    mode, op, retry = payload.get("mode"), payload.get("operator") or "cli", bool(payload.get("retry_code"))
    limit = payload.get("limit")
    if mode == "ingest":
        bd = Path(payload["path"])
        _queue(db, ingest_batch(db, bd, retry, limit), op, limit, False, scope=f"批次 {bd.name}", retry_code=retry)
    elif mode == "manifest":
        _queue(db, src_backlog(db, Path(payload["path"]), Path(payload["dir"]), retry, limit), op, limit, False,
               scope="清单", retry_code=retry)
    else:
        r = src_backlog_db(db, Path(payload["dir"]), retry, after=payload.get("after"), size=DB_CHUNK)
        _queue(db, r, op, limit, False, scope="库内回扫", retry_code=retry)
        if r.cursor:
            enqueue_backfill(db, {**payload, "after": r.cursor})


def enqueue_daily(db: Session) -> int:
    """#2117 B86：每日运维排 SRC 积压回扫（只排队）：KB_INGEST_DIR 下每个回传批次一个 ingest 回扫，KB_BATCH_DIR
    （下载目录根）一个库内回扫；已有排队中、执行中的回扫任务就整轮不排（不重复）。返回排了几个。
    #2156：都带 retry_code——旧口径文号卡点（_stale_code）重排一次，重跑后记了 code_rule 即不再排（自限）；
    以前不带，B87 放行对存量卡点一直不生效，回传批次来的条目库内回扫又找不到清单，手动 --retry-code 也排不到。"""
    from ..core.config import get_settings

    if db.scalar(select(Job.id).where(Job.kind == BACKFILL_JOB, Job.status.in_((jobs.QUEUED, jobs.RUNNING)))
                 .limit(1)) is not None:
        return 0
    s = get_settings()
    payloads = []
    if s.kb_ingest_dir and Path(s.kb_ingest_dir).is_dir():
        payloads += [backfill_payload("ingest", "platform", path=str(bd), retry_code=True) for bd in ingest_batches(Path(s.kb_ingest_dir))]
    if s.kb_batch_dir and Path(s.kb_batch_dir).is_dir():
        payloads.append(backfill_payload("db", "platform", src_dir=str(Path(s.kb_batch_dir)), retry_code=True))
    for p in payloads:
        enqueue_backfill(db, p)
    return len(payloads)


def src_backfill(db: Session, manifest: Path | None, src_dir: Path, operator: str, limit: int | None = None,
                 dry_run: bool = False, retry_code: bool = False) -> Backfill:
    """每份原件排一个 kb.source_fill；暂停期间照排，补全通过也转人工（run 里写明）。
    manifest 为 None 时按库内在审 SRC 回扫（src_backlog_db，#2059），src_dir 是下载目录根。"""
    r = (src_backlog(db, manifest, src_dir, retry_code) if manifest is not None
         else src_backlog_db(db, src_dir, retry_code))
    return _queue(db, r, operator, limit, dry_run, retry_code=retry_code)


def ingest_backfill(db: Session, root: Path, operator: str, limit: int | None = None, dry_run: bool = False,
                    retry_code: bool = False) -> Backfill:
    return _queue(db, ingest_backlog(db, root, retry_code), operator, limit, dry_run, retry_code=retry_code)


# ---- 在审 SRC 按入库路径计数（#2065 第 1 条）：只读，只出计数 ----

ORIGINS = {"filled": "已有补全记录",
           "ingest": "入库流水线（KB_INGEST_USER 入库或 G- 批次；清单只在临时目录，用 --ingest 回扫）",
           "upload": "上传起草（U 批次）",
           "manifest": "下载清单入库（kb-source-publish / kb-source-split + kb-import）",
           "renamed": "条目编号与依据文件名对不上（清单改过标题，按现清单匹配不上）",
           "other": "不是依据原文切条编号（条目文件直接导入）"}


def stuck_label(k: str) -> str:
    if k.startswith("code:"):
        return f"{STUCK['code']}（{CODE_CHECKS.get(k[5:], k[5:])}）"
    return STUCK.get(k, k)


def origins(db: Session) -> dict:
    """在审 SRC 版本按入库路径计数；"stuck" 是已有补全记录的卡点分布（code 再按 code_check 细分）。
    批次号 batch_key：流水线发布的记 G-，其余 CLI 入库都是投毒防护的 M-<日期>-<操作人>，所以流水线转人工的靠操作人认。"""
    from ..core.config import get_settings
    from .ingest_run import PREFIX

    ingest_user = get_settings().kb_ingest_user
    fills: dict[int, dict] = {}
    for vid, f in db.execute(select(KbReview.version_id, KbReview.findings).where(KbReview.review_role == ROLE)
                             .order_by(KbReview.id)):
        fills[vid] = f or {}                                  # 同一版本取最后一条
    out: dict = {k: 0 for k in ORIGINS}
    stuck: dict[str, int] = {}
    rows = db.execute(select(KbVersion.id, KbVersion.batch_key, KbVersion.created_by, KbVersion.ref_document,
                             KbItem.import_key)
                      .join(KbItem, KbItem.id == KbVersion.item_id)
                      .where(KbVersion.status == "in_review", KbItem.doc_type == "SRC"))
    for vid, batch, by, ref, key in rows:
        batch, key = batch or "", key or ""
        if vid in fills:
            out["filled"] += 1
            sf = fills[vid].get("source_fill") or {}
            for k in sf.get("stuck") or []:
                k = f"code:{sf.get('code_check') or '未细分'}" if k == "code" else k
                stuck[k] = stuck.get(k, 0) + 1
        elif batch.startswith(PREFIX) or (ingest_user and by == ingest_user):
            out["ingest"] += 1
        elif re.fullmatch(r"U\d+", batch):
            out["upload"] += 1
        elif not key.startswith("src-"):
            out["other"] += 1
        elif not key.startswith(sources.src_key(ref or "", "x")[:-1]):
            out["renamed"] += 1
        else:
            out["manifest"] += 1
    out["stuck"] = stuck
    return out


def _confidential_ids(db: Session) -> dict[int, dict]:
    fills: dict[int, dict] = {}
    for vid, f in db.execute(select(KbReview.version_id, KbReview.findings).where(KbReview.review_role == ROLE)
                             .order_by(KbReview.id)):
        fills[vid] = (f or {}).get("source_fill") or {}          # 同一版本取最后一条
    return {vid: sf for vid, sf in fills.items() if "confidential" in (sf.get("stuck") or [])}


RECHECK_ACTION = "kb.source_fill_guard_recheck"


def guard_recheck(db: Session, operator: str, apply: bool = False) -> dict:
    """#2152（负责人 12-24 批准，红线 3）：在审 SRC 补全卡在机密级的版本按现行 guard 重检，规则不放宽、不加豁免。
    补全时已记命中类别的（原件全文命中）保持卡住；没记类别的按条目正文重算：命中则保持卡住并补记类别与次数，
    未命中则去掉 confidential、标记放回，由 SRC 积压回扫（enqueue_daily → jobs.enqueue）重排补全——
    补全时原件全文仍经网关 guard，命中照样卡住。apply=False 只计数不写库；审计只记条数、类别、摘要哈希。"""
    from ..services import guard

    stuck = _confidential_ids(db)
    out: dict = {"total": 0, "released": 0, "kept": 0, "recorded": 0, "versions": {}, "hits": {}, "queued": 0,
                 "contacts": 0}
    released: list[int] = []
    ids = list(stuck)
    for i in range(0, len(ids), 500):
        rows = db.execute(select(KbVersion.id, KbVersion.title, KbVersion.summary, KbVersion.applicability,
                                 KbVersion.body)
                          .join(KbItem, KbItem.id == KbVersion.item_id)
                          .where(KbVersion.id.in_(ids[i:i + 500]), KbVersion.status == "in_review",
                                 KbItem.doc_type == "SRC"))
        for vid, *parts in rows:
            out["total"] += 1
            hits = stuck[vid].get("guard")
            new = False
            if hits:
                out["recorded"] += 1
            else:
                hits = guard.check("\n".join(p or "" for p in parts)).counts()
                new = bool(hits)
            contacts = bool(hits) and set(hits) <= CONTACT_LABELS      # #2317：只含邮箱 / 手机号的，补全时会脱敏
            if contacts:
                out["contacts"] += 1
            if not hits or contacts:
                out["released"] += 1
                released.append(vid)
            else:
                out["kept"] += 1
                for k, n in hits.items():
                    out["versions"][k] = out["versions"].get(k, 0) + 1
                    out["hits"][k] = out["hits"].get(k, 0) + int(n)
            if not apply or not (new or not hits or contacts):
                continue
            r = db.scalar(select(KbReview).where(KbReview.version_id == vid, KbReview.review_role == ROLE)
                          .order_by(KbReview.id.desc()).limit(1))          # 与 _confidential_ids 一致取最后一条
            sf = dict((r.findings or {}).get("source_fill") or {})
            if hits and not contacts:
                sf["guard"] = hits
            else:
                sf["stuck"] = [k for k in sf.get("stuck") or [] if k != "confidential"]
                sf["requeue"] = "guard_mask" if contacts else "guard_recheck"
                sf["done"] = list(sf.get("done") or []) + [
                    "命中只有电子邮箱、手机号，补全时脱敏，放回补全队列" if contacts
                    else "现行机密级检测重检未命中，放回补全队列"]
            r.findings = {**(r.findings or {}), "source_fill": sf}
    if apply:
        db.commit()
        digest = hashlib.sha256(",".join(map(str, sorted(released))).encode()).hexdigest()[:16]
        audit.record(db, actor=operator, action=RECHECK_ACTION, result="allowed", total=out["total"],
                     released=out["released"], kept=out["kept"], categories=out["versions"], ids_hash=digest,
                     contacts=out["contacts"])
        if released:
            out["queued"] = enqueue_daily(db)
            db.commit()
    return out


def guard_stats(db: Session) -> dict:
    """#2143：在审 SRC 补全卡在机密级的版本按 guard 命中类别计数（只读，只出类别与次数，不出原文）。
    新记录取补全时落下的 findings.source_fill.guard；旧记录没记类别的按条目正文重算（近似，原件全文不在库里）。"""
    from ..services import guard

    fills = _confidential_ids(db)
    ids = list(fills)
    out: dict = {"total": 0, "recorded": 0, "recomputed": 0, "clean": 0, "versions": {}, "hits": {}}
    for i in range(0, len(ids), 500):
        rows = db.execute(select(KbVersion.id, KbVersion.title, KbVersion.summary, KbVersion.applicability,
                                 KbVersion.body)
                          .join(KbItem, KbItem.id == KbVersion.item_id)
                          .where(KbVersion.id.in_(ids[i:i + 500]), KbVersion.status == "in_review",
                                 KbItem.doc_type == "SRC"))
        for vid, *parts in rows:
            out["total"] += 1
            hits = fills[vid].get("guard")
            if hits:
                out["recorded"] += 1
            else:
                hits = guard.check("\n".join(p or "" for p in parts)).counts()
                out["recomputed" if hits else "clean"] += 1
            for k, n in hits.items():
                out["versions"][k] = out["versions"].get(k, 0) + 1
                out["hits"][k] = out["hits"].get(k, 0) + int(n)
    return out
