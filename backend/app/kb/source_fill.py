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
import re
import secrets
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import call
from ..core import audit
from ..models import KbItem, KbReview, KbVersion
from ..services import gateway, jobs
from . import autopublish, candidate, doc_code, parse, sources
from . import review as rv

AGENT = "kb-reviewer"
REVIEWER = f"agent:{AGENT}"
ROLE = "agent_fill"
JOB = "kb.source_fill"
FILLABLE = ("code", "timely", "ocr_confidence")
STUCK = {"agent": "Agent 不可用或拿不准", "code": "文号或标准号原文里找不到", "timely": "施行日期或现行状态核不过",
         "ocr_confidence": "文字识别件 Agent 也读不清", "confidential": "原件含机密级内容，未发送给模型",
         "boundary": "条款含测评 / 认证结论用语", "verify": "补全后程序复核仍未通过", "changed": "原件与待审版本不一致",
         "paused": "Agent 已补全，因自动发布暂停转人工"}
HEAD_CHARS = 6_000
TAIL_CHARS = 2_000
COPY = ("title", "summary", "applicability", "source_detail", "ref_document", "ref_version", "ref_status", "ref_code",
        "ref_replaced_by", "effective_date")
OUTPUT_RULES = """
---
# 平台调用说明（依据原文元数据补全）
本次不是条目审核：下载清单缺了下面这份官方原件的部分元数据，请**只根据给出的原件正文**读出，**只输出一个 JSON 对象**：
{"code": "文号或标准号，照原文逐字抄写；原文没有就留空", "publisher": "发布机关，照原文抄写；没有留空",
 "effective": "施行日期 YYYY-MM-DD；原文没写具体日期留空", "status": "current | repealed | unknown",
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


def payload(operator: str, d: sources.Doc, path: Path, failed: list[str], batch: str = "") -> dict:
    return {"doc": _doc_json(d), "path": str(path), "operator": operator, "failed": failed, "batch": batch}


def enqueue(db: Session, operator: str, d: sources.Doc, path: Path, failed: list[str], batch: str = "") -> int | None:
    return jobs.enqueue(db, JOB, payload(operator, d, path, failed, batch), created_by=operator, max_attempts=3)


def prior(db: Session, d: sources.Doc) -> sources.Doc:
    """同一原件（sha256 相同）上次 Agent 补全并核过的元数据回填到清单行，清单已写的字段不覆盖。"""
    if not d.sha256:
        return d
    rows = db.scalars(select(KbReview.findings).join(KbVersion, KbVersion.id == KbReview.version_id)
                      .where(KbVersion.ref_document == d.title, KbReview.review_role == ROLE,
                             KbReview.decision == "approve").order_by(KbReview.id.desc()).limit(5))
    for f in rows:
        sf = (f or {}).get("source_fill") or {}
        if sf.get("sha256") != d.sha256:
            continue
        filled = sf.get("filled") or {}
        if filled.get("code") and not d.code.strip():
            d = dataclasses.replace(d, code=str(filled["code"]))
        if filled.get("publisher") and not d.publisher.strip():
            d = dataclasses.replace(d, publisher=str(filled["publisher"]))
        if filled.get("effective") and (d.effective is None or d.effective > date.today()):
            d = dataclasses.replace(d, effective=date.fromisoformat(filled["effective"]))
        if filled.get("version") and "通过" not in d.version:
            d = dataclasses.replace(d, version=str(filled["version"]))
        return d
    return d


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


def _ask(db: Session, d: sources.Doc, failed: list[str], text: str) -> tuple[str, dict, str]:
    """返回 (状态 ok / agent / confidential, Agent 返回, 模型)。"""
    try:
        doc = call.load(db, AGENT)
        r = call.call(db, AGENT, _message(d, failed, text), actor=AGENT, doc=doc, extra=OUTPUT_RULES,
                      parse=call.json_object, role="review")
    except call.AgentUnavailable:
        return "agent", {"note": "知识审核 Agent 未登记、已停用或 md 缺失"}, ""
    except gateway.BlockedError:
        return "confidential", {}, ""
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
        # #2059：Agent 没抄出文号时按采集清单同一程序规则（doc_code，#1749）从标题、文件名、正文开头抽一次；
        # 法律原件不载主席令号的，取“通过 / 修正”日期作版本（#1288 同口径），文号可空
        from .prereview import is_law

        # Agent 抄了却对不上（编的、抄错的）照旧转人工；只有 Agent 留空时才用程序抽的、才取法律版本兜底
        if code:
            if plausible_code(code) and in_text(code, text):
                filled["code"] = code
            else:
                stuck.append("code")
        elif plausible_code(cand := doc_code.extract_code(d.title, text, d.file)) and in_text(cand, text):
            filled["code"] = cand
        elif is_law(d.title) and (ver := doc_code.law_version(text)):
            filled["version"] = ver
        else:
            stuck.append("code")
    publisher = str(reply.get("publisher") or "").strip()[:100]
    if not d.publisher.strip() and in_text(publisher, text):
        filled["publisher"] = publisher
    try:
        eff = date.fromisoformat(str(reply.get("effective") or "")) if reply.get("effective") else None
    except ValueError:
        eff = None
    if eff is not None and date_in_text(eff, text) and eff <= date.today():
        filled["effective"] = eff.isoformat()
    if "timely" in failed and ("effective" not in filled or reply.get("status") != "current"):
        stuck.append("timely")
    elif reply.get("status") == "repealed" and "timely" not in stuck:
        stuck.append("timely")                     # Agent 读到废止：清单写现行也是真例外
    if "ocr_confidence" in failed and reply.get("readable") is not True:
        stuck.append("ocr_confidence")
    out = dataclasses.replace(d, code=filled.get("code", d.code), publisher=filled.get("publisher", d.publisher),
                              version=filled.get("version", d.version),
                              effective=date.fromisoformat(filled["effective"]) if "effective" in filled else d.effective)
    return out, filled, stuck


def _versions(db: Session, entries: list[sources.Entry]) -> list[tuple[sources.Entry, KbVersion]]:
    out = []
    for e in entries:
        item = db.scalar(select(KbItem).where(KbItem.import_key == e.key))
        v = None if item is None else db.scalar(select(KbVersion).where(KbVersion.item_id == item.id)
                                                .order_by(KbVersion.version.desc()).limit(1))
        if v is not None and v.status == "in_review" and db.scalar(
                select(KbReview.id).where(KbReview.version_id == v.id, KbReview.review_role == ROLE).limit(1)) is None:
            out.append((e, v))
    return out


def run(db: Session, payload: dict, ids: list[int] | None = None, sample_ids: list[int] | None = None) -> dict:
    """一份原件的 Agent 补全与程序复核；返回计数（published / manual / sampled / skipped）。
    ids / sample_ids：入库流水线（batch）同步调用时收集本份发布、抽中的版本，随本批一起评测、退化整批撤回、评测过了再排抽检。"""
    d, failed = _doc(payload["doc"]), [k for k in payload.get("failed", []) if k in sources.VERIFY_RULES]
    counts = {"published": 0, "manual": 0, "sampled": 0, "skipped": 0}
    path = Path(payload["path"])
    if not path.is_file():
        counts["skipped"] = 1
        return counts
    data = path.read_bytes()
    entries, _, _ = sources.split_doc(d, data)
    targets = _versions(db, entries)
    if not targets:
        counts["skipped"] = 1
        return counts
    text = _text(d, data)
    done: list[str] = []
    filled: dict[str, str] = {}
    model = ""
    if d.sha256 and hashlib.sha256(data).hexdigest() != d.sha256:
        stuck = ["changed"]
    elif not fillable(d, failed):
        stuck = ["verify"]
    else:
        status, reply, model = _ask(db, d, failed, text)
        if status != "ok":
            stuck = [status]
            if reply.get("note"):
                done.append(str(reply["note"])[:100])
        else:
            done.append("已读原件正文")
            d2, filled, stuck = check(d, failed, reply, text)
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
    paused = "" if stuck else available(db)
    if paused:
        stuck, done = ["paused"], done + [f"自动发布已暂停（{paused}）"]
    if filled:
        done.append("补全并在原文定位：" + "、".join(filled))
    findings = {"source_fill": {"filled": filled, "stuck": stuck, "done": done, "rules": failed,
                                "sha256": d.sha256, "model": model}}
    if stuck:
        comment = ("知识审核 Agent 补全依据原文元数据：" + ("；".join(done) or "未完成") + "；卡在："
                   + "、".join(STUCK[k] for k in stuck) + "，转人工审核")
        for _, v in targets:
            db.add(KbReview(version_id=v.id, reviewer=REVIEWER, review_role=ROLE, decision="flag",
                            comment=comment[:1000], findings=findings))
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
            db.add(KbReview(version_id=v.id, reviewer=REVIEWER, review_role=ROLE, decision="approve",
                            comment=("知识审核 Agent 补全依据原文元数据，程序复核通过：" + "、".join(filled))[:1000],
                            findings=findings))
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
    audit.record(db, actor=REVIEWER, action="kb.source_fill", result="allowed",
                 title_hash=hashlib.sha256(d.title.encode()).hexdigest()[:16], rules=failed, filled=sorted(filled),
                 stuck=stuck, model=model, published=counts["published"], manual=counts["manual"],
                 sampled=counts["sampled"], skipped=counts["skipped"])
    return counts


def backlog(db: Session) -> list[KbVersion]:
    """积压回扫（issue 1986 第 3 条）：在审、适用知识审核 Agent（agent_review.eligible / advisory）却没有任何 Agent 审核记录的版本。"""
    from . import agent_review

    out = []
    for v in db.scalars(select(KbVersion).where(KbVersion.status == "in_review").order_by(KbVersion.id)):
        if (agent_review.eligible(v) or agent_review.advisory(v)) and not any(
                r.review_role == agent_review.ROLE for r in v.reviews):
            out.append(v)
    return out


@jobs.handler(JOB, with_db=True, model=True)
def _job(db: Session, payload: dict, ctx: jobs.JobContext) -> None:
    run(db, payload)


# ---- SRC 积压回扫（issue 2027）：不重跑清单入库，按清单找在审、没有补全记录的版本排 kb.source_fill ----

SKIP_REASONS = {"no_manifest": "清单里找不到这份原件（按名称、原网址）", "missing": "原件文件不存在", "parse": "原件解析失败", "no_review": "没有在审版本",
                "done": "在审版本都已有补全记录", "passed": "核验已全过（不需补全）",
                "sha256": "原件 sha256 与清单不一致或清单没写", "official_source": "原网址不在官方白名单",
                "complete": "没有切出条款", "continuous": "条号不连续（疑似漏切）", "status": "清单写的不是“现行”"}


@dataclasses.dataclass
class Backfill:
    queue: list[tuple[sources.Doc, Path, list[str], int]] = dataclasses.field(default_factory=list)
    done: int = 0                                  # 已有补全记录的在审版本条数
    reasons: dict[str, int] = dataclasses.field(default_factory=dict)   # 不交 Agent 的份数，按原因
    left: dict[str, int] = dataclasses.field(default_factory=dict)      # 库内回扫（#2059）：不交 Agent 的在审条数，按原因

    def skip(self, key: str) -> None:
        self.reasons[key] = self.reasons.get(key, 0) + 1


def _reason(d: sources.Doc, failed: list[str]) -> str:
    if not failed:
        return "passed"
    for k in ("sha256", "official_source", "complete", "continuous"):
        if k in failed:
            return k
    return "status"


def _judge(db: Session, out: Backfill, d: sources.Doc, f: Path) -> None:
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
    for e in entries:
        item = db.scalar(select(KbItem).where(KbItem.import_key == e.key))
        v = None if item is None else db.scalar(select(KbVersion).where(KbVersion.item_id == item.id)
                                                .order_by(KbVersion.version.desc()).limit(1))
        if v is None or v.status != "in_review":
            continue
        has = db.scalar(select(KbReview.id).where(KbReview.version_id == v.id, KbReview.review_role == ROLE)
                        .limit(1)) is not None
        filled, pending = filled + has, pending + (not has)
    out.done += filled
    if not pending:
        out.skip("done" if filled else "no_review")
        return
    failed = sources.verify(d, data, entries, rejected)
    if fillable(d, failed) and not (d.sha256 and hashlib.sha256(data).hexdigest() != d.sha256):
        out.queue.append((d, f, failed, pending))
    else:
        out.skip(_reason(d, failed))


def src_backlog(db: Session, manifest: Path, src_dir: Path) -> Backfill:
    """只读：清单里每份原件按 kb-source-publish 同一口径核一遍，
    在审版本里有没有 agent_fill 记录的、核验没过的规则全在 FILLABLE（且清单写现行）的才进 queue。"""
    out = Backfill()
    docs, _ = sources.read_manifest(manifest.read_bytes())
    for d in docs:
        _judge(db, out, d, src_dir / d.file)
    return out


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


def src_backlog_db(db: Session, root: Path) -> Backfill:
    """#2059：不依赖指定清单，从库里出发——在审、没有 agent_fill 记录的 SRC 版本按依据文件名（ref_document）归份，
    到下载目录下所有清单里按名称、再按来源说明里的原网址找原件，再按 _judge 同一口径核。
    找不到清单的记“清单里找不到这份原件”，left 按原因记条数，便于判断积压卡在哪。"""
    out = Backfill()
    filled_ids = set(db.scalars(select(KbReview.version_id).where(KbReview.review_role == ROLE)))
    groups: dict[str, list[KbVersion]] = defaultdict(list)
    for v in db.scalars(select(KbVersion).join(KbItem, KbItem.id == KbVersion.item_id)
                        .where(KbVersion.status == "in_review", KbItem.doc_type == "SRC").order_by(KbVersion.id)):
        if v.id not in filled_ids:
            groups[v.ref_document].append(v)
    by_title, by_url = _manifests(root)
    urls = {t: {m.group(0) for v in vs if (m := _URL.search(v.source_detail or ""))} for t, vs in groups.items()}
    owners: dict[str, int] = defaultdict(int)
    for us in urls.values():
        for u in us:
            owners[u] += 1
    for title, vs in groups.items():
        cands = by_title.get(title[:200]) or []
        if not cands and len(urls[title]) == 1:
            # 按原网址找只在一对一时用：库里只有这一份用这个网址、清单里这个网址也只对应一个名称
            u = next(iter(urls[title]))
            hit = by_url.get(u, [])
            if owners[u] == 1 and len({d.title for d, _ in hit}) == 1:
                cands = hit
        if not cands:
            out.skip("no_manifest")
            out.left["no_manifest"] = out.left.get("no_manifest", 0) + len(vs)
            continue
        d, f = _pick(cands)
        if d.title[:200] != title:                 # 按原网址找到、清单名称改过：按库里的名称切，key 才对得上
            d = dataclasses.replace(d, title=title)
        before = dict(out.reasons)
        _judge(db, out, d, f)
        for k, n in out.reasons.items():
            if n != before.get(k, 0):
                out.left[k] = out.left.get(k, 0) + len(vs)
    return out


def src_backfill(db: Session, manifest: Path | None, src_dir: Path, operator: str, limit: int | None = None,
                 dry_run: bool = False) -> Backfill:
    """每份原件排一个 kb.source_fill；暂停期间照排，补全通过也转人工（run 里写明）。
    manifest 为 None 时按库内在审 SRC 回扫（src_backlog_db），src_dir 是下载目录根。"""
    r = src_backlog(db, manifest, src_dir) if manifest is not None else src_backlog_db(db, src_dir)
    if limit is not None:
        r.queue = r.queue[:max(limit, 0)]
    if not dry_run:
        for d, f, failed, _ in r.queue:
            enqueue(db, operator, d, f, failed)
        audit.record(db, actor=operator, action="kb.source_fill_backfill", result="allowed", queued=len(r.queue),
                     versions=sum(n for *_, n in r.queue), done=r.done, reasons=r.reasons, left=r.left)
    return r
