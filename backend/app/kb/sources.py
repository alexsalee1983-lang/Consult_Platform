"""依据原文切条（二期 B7，二期开发计划第十一节）：python -m app.cli kb-source-split <清单.csv> --dir <资料目录> --out <目录>。

公开资料下载后，条款号和原文只取官方原件、机械切分，不经模型改写；模型起草的解读、映射只能引用切出来的条款。

- 输入是下载清单（CSV，UTF-8，表头中英文都认，见 COLUMNS）和资料目录。获取方式不是“已下载”的行跳过。
- 切分方式（清单“切分方式”列，不填按文号判断）：
  - law 按条：法律法规按“第 X 条”切，条号必须从第一条起逐条递增（防止正文里换行开头的“第 X 条”被误切），
    章、节名写进摘要；
  - item 按项：附件、指引（如事件分级指南、合规审计指引）按“一、二、三”切，项号必须从一起逐项递增，
    “（一）”“1.”这类下一级编号留在本项正文里；
  - section 按章节：NIST 等允许收原文的资料，按“AC-2 ……”这类控制号或“3.1 ……”这类编号标题切；
  - article 外文按条：境外法律（英、法、葡、阿拉伯、印尼、越南、泰文）按“Article 3”“Article (3):”“Artigo 3.º”
    “Art. 3”“Section 3”“Pasal 3”“Điều 3.”“มาตรา ๓”“المادة (3)”或行首“3.”“3.—(1)”切，条号必须从 1 起逐条递增；从每个“第 1 条”起各切一遍，取正文最多的
    一遍（跳过目录、颁布条款），SCHEDULE / ANNEX / ANEXO 起为附件、不并进最后一条；
  - notice 通知类公文（#2038）：没有“第 X 条”、以“一、（一）1.”分级的通知、意见，按“一、”切，大项下有“（一）”的
    按“一、（一）”再切，条号取原文序号；落款、日期、附件清单不并入条款正文，附件（“附件1”起）按附件单独切；
    切分方式留空（law）切不出“第 X 条”时先认通知类公文，再按境外法律 article 切；
  - catalog 条款目录：国家标准、行业标准、国际标准（GB / GB/T / GB/Z / JR/T / GM/T / DL/T / YD/T、ISO / IEC / ISO/IEC /
    IEEE / ETSI / EN / BS / ANSI / ITU-T 开头的不填也按目录）
    只收条款号和条款标题，**不收正文**（二期开发计划第六节：标准原文版权），原件只留在下载目录供审改对照。
  - 公司已获授权的标准（五期 B44，决策记录 2026-11-30）：清单“版权授权”列写授权依据（合同号或授权文号），
    不填切分方式时按 section 收正文，来源说明写授权依据、正文末注明仅限内部使用；没写授权依据的标准
    切分方式写成 catalog 以外的一律整份跳过并说明，正文不会因清单误填入库。
- 每条一个条目文件（app/kb/files.py 格式）：L4、doc_type SRC（依据原文）、产品 GEN、阶段 通用、来源 public，
  带文件名、版本、现行状态、文号或标准号、施行日期、替代文件。key = src-<文件名哈希>-<条款号>，
  同一文件重新下载新版后再切，key 不变，kb-import 建新版本、历史版本保留。
- 每条先过机密级检测，命中的写进 _rejected/ 并注明类别（不写原文）。
- 只生成文件，不入库、不调模型：核对后用 kb-import --submit 导入，审核时抽检即可（机械切分）。
- 核验（二期 B10，verify）：原网址在官方网站白名单里、清单写了原件 sha256 且一致、写了文号或标准号、切出了条款、法规条号连续
  没有漏切。被机密级检测退回的条款不入库、单列在 _rejected/，不影响同一份其余条款自动发布，这一份按
  KB_SAMPLE_RATE_SRC_PARTIAL 抽检（负责人 2026-11-16 定）。结果写进 _report.json 的 failed；kb-source-publish 据此决定自动发布还是转人工
  （app/kb/autopublish.py）。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

from ..services import guard
from . import labels, ocr, parse
from .meta import MetaError
from .files import Entry, EntryError, format_entry, parse_entry
from .items import ItemMeta, VersionContent

# 清单列：内部名 → 认得的表头
COLUMNS = {
    "file": ("文件名", "file"),
    "title": ("名称", "文件名称", "标准名称", "title"),
    "code": ("文号/标准号", "文号", "标准号", "文号或标准号", "code"),
    "publisher": ("发布机关", "publisher"),
    "published": ("发布日期", "published"),
    "effective": ("施行日期", "实施日期", "effective_date"),
    "status": ("现行状态", "状态", "status"),
    "version": ("版本", "version"),
    "url": ("原网址", "url"),
    "mode": ("切分方式", "mode"),
    "domain": ("一级目录", "domain"),
    "industries": ("适用行业", "industries"),
    "replaced_by": ("替代文件", "替代关系", "replaced_by"),
    "obtained": ("获取方式", "obtained"),
    "license": ("版权授权", "授权依据", "license"),
    "sha256": ("sha256", "SHA256", "原件sha256", "原件 sha256", "原件哈希", "网页原件sha256"),
}
STATUS = {"现行": "current", "现行有效": "current", "有效": "current", "即将实施": "upcoming", "尚未施行": "upcoming",
          "已废止": "repealed", "废止": "repealed", "失效": "repealed", "已被替代": "superseded", "被替代": "superseded",
          "已修订": "superseded", "current": "current", "upcoming": "upcoming", "repealed": "repealed",
          "superseded": "superseded"}
MODES = {"law": "law", "按条": "law", "条": "law", "item": "item", "按项": "item", "项": "item",
         "section": "section", "按章节": "section", "章节": "section",
         "catalog": "catalog", "条款目录": "catalog", "目录": "catalog",
         "article": "article", "外文按条": "article", "notice": "notice", "按通知": "notice", "通知": "notice"}
# 国内标准与国际标准（B44：ISO、IEC、ISO/IEC、IEEE、ETSI、EN、BS、ANSI，可带 TS / TR / PAS 等；ITU-T X.509 这类）；
# NIST 等美国政府出版物不在此列（可收原文，按 section）
STANDARD_CODE = re.compile(r"^\s*(?:(?:GB/T|GB/Z|GB|JR/T|GM/T|DL/T|YD/T|GA/T|GA)\s*\d"
                           r"|(?:ISO/IEC|ISO|IEC|IEEE|ETSI|EN|BS|ANSI)(?:\s*(?:TS|TR|PAS|EN|ES|Guide|Std))?\s*\d"
                           r"|ITU-T\s*[A-Z]\.?\s*\d)", re.I)
CATALOG_NOTE = "（条款目录：标准原文受版权保护，知识库不收全文，请查阅原件。）"
LICENSED_NOTE = "（标准原文按公司授权收录，仅限平台内部使用。）"
MAX_CLAUSE_CHARS = 6000

_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNIT = {"十": 10, "百": 100, "千": 1000}
_NUM = "零〇一二三四五六七八九十百千两"
_ARTICLE = re.compile(rf"^\s*第([{_NUM}\d]+)[条條](?:之([{_NUM}\d]+))?[\s　]*(.*)$")
_CHAPTER = re.compile(rf"^\s*第([{_NUM}\d]+)(章|节|節)[\s　]*(.*)$")
_APPENDIX = re.compile(r"^\s*附\s*件[一二三四五六七八九十\d]*[:：]?\s*[^。；，]{0,40}$")
_PAGE_NO = re.compile(r"\s*(?:[—－]\s*\d{1,3}\s*[—－]|-\s\d{1,3}\s-)\s*")
_ITEM = re.compile(rf"^\s*([{_NUM}]+)、[\s　]*(.*)$")
_CONTROL = re.compile(r"^\s*([A-Z]{2,3}-\d{1,2}(?:\(\d{1,2}\))?)\s+(\S.{0,80})$")
_NUMBERED = re.compile(r"^\s*((?:[A-Z]\.)?\d{1,2}(?:\.\d{1,2}){0,3})[\s　]+([^\s　].{0,60})$")
# CSF 2.0 子类 GV.OC-01、隐私框架 ID.IM-P1、SSDF 任务 PO.1.1 / 实践 PO.1、AI RMF GOVERN 1.1：编号后必须带冒号
#（800-61r3 等引用 CSF 编号的表格没有冒号，不当标题）；行首可有列表符 o / •
_FRAMEWORK_ID = re.compile(r"^\s*(?:[o•▪]\s+)?([A-Z]{2}\.[A-Z]{2}-P?\d{1,2}|[A-Z]{2}\.\d{1,2}(?:\.\d{1,2})?"
                           r"|(?:GOVERN|MAP|MEASURE|MANAGE) \d{1,2}\.\d{1,2}):\s*(\S.*)$")
# 英文文献章节号后带点：“1. Introduction”“3.1. CSF Profiles”（只认大写字母开头的英文标题）
_NUMBERED_DOT = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3})\.\s+([A-Z][^\s].{0,60})$")
# 英文文献后附部分：“References”“Appendix A. Glossary”单独成条，不并进最后一节（四期 A47，800-61r3）
_BACK_MATTER = re.compile(r"^\s*(?:(References|Bibliography)|(Appendix [A-Z])\.\s+([A-Z].{0,60}))$")
_TOC_LINE = re.compile(r"\.{4,}|…{2,}|\s\d+$")      # 目录行：引导点、行末页码
# #1120：文字识别件、方正文字层的条款号写法：全角“８．１．５．２”、OCR 点后带空格“8. 1. 5. 2”、紧贴标题“8.1.6.2制定和发布”
_WIDE_NUM = str.maketrans("０１２３４５６７８９．", "0123456789.")
_LOOSE_NO = re.compile(r"^\s*(\d{1,2}(?:\s*\.\s*\d{1,2}){1,3})(?=$|[\s　]*[\u4e00-\u9fff])[\s　]*")   # 只认中文标题或单独成行
_BARE_NO = re.compile(r"^\d{1,2}(?:\.\d{1,2}){1,3}$")    # 只有编号的行（编号与标题分行，至少两级，单个数字像页码不认）
# 超长条款按句切成几条（续 2、续 3……），不截断（四期 A47）
_SENTENCE_END = re.compile(r"(?<=[。；！？])|(?<=[.;!?])\s+|(?=•)")
_COMMA = re.compile(r"[，,、]")


def cn_int(s: str) -> int:
    """中文或阿拉伯数字的条号 → 整数：二十一 → 21，一百零三 → 103。认不出返回 0。"""
    if s.isdigit():
        return int(s)
    total, cur = 0, 0
    for ch in s:
        if ch in _CN:
            cur = _CN[ch]
        elif ch in _CN_UNIT:
            total += (cur or 1) * _CN_UNIT[ch]
            cur = 0
        else:
            return 0
    return total + cur


@dataclass
class Doc:
    file: str
    title: str
    code: str = ""
    publisher: str = ""
    published: str = ""
    effective: date | None = None
    status: str = "current"
    version: str = ""
    url: str = ""
    mode: str = "law"
    domain: str = "CMP"
    industries: list[str] = field(default_factory=lambda: ["通用"])
    replaced_by: str = ""
    sha256: str = ""
    license: str = ""      # 版权授权依据（B44）：标准有它才收正文
    code_exempt: bool = False   # 六期 B87：Agent 明确答原文没有文号（has_code=false）；放不放行由 codeless_ok 复核


@dataclass
class Piece:
    clause: str          # 条款号：第二十一条 / AC-2 / 8.1.5
    key_part: str        # 用在 key 里：21 / ac-2 / 8-1-5
    heading: str         # 条款标题（按章节、目录时）
    text: str            # 原文（目录方式为空）
    context: str = ""    # 所在章、节


@dataclass
class DocResult:
    file: str
    title: str
    mode: str
    entries: int = 0
    rejected: int = 0
    message: str = ""
    failed: list[str] = field(default_factory=list)     # 核验没通过的规则（VERIFY_RULES 的键）
    truncated: int = 0      # #2527 D4：条文末不是句末标点的条数（只记数，不拦发布；供取数核对截断集中在哪些原件）


@dataclass
class SplitReport:
    docs: list[DocResult] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return {"docs": [d.__dict__ for d in self.docs], "skipped": self.skipped}


# ---- 清单 ----

def _parse_date(s: str) -> date | None:
    s = s.strip().replace("/", "-").replace(".", "-")
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s) or re.match(r"^(\d{4})年(\d{1,2})月(\d{1,2})日$", s)
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def read_manifest(data: bytes) -> tuple[list[Doc], list[str]]:
    """返回 (要切的文件, 跳过说明)。"""
    text = data.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    docs: list[Doc] = []
    skipped: list[str] = []
    for n, raw in enumerate(rows, 2):
        row = {k: next((str(raw[h]).strip() for h in names if raw.get(h) not in (None, "")), "")
               for k, names in COLUMNS.items()}
        where = f"第 {n} 行 {row['file'] or row['title']}"
        if row["obtained"] and row["obtained"] not in ("已下载", "downloaded"):
            skipped.append(f"{where}：获取方式为“{row['obtained']}”，跳过")
            continue
        if not row["file"] or not row["title"]:
            skipped.append(f"{where}：缺文件名或名称，跳过")
            continue
        status = STATUS.get(row["status"] or "现行")
        if status is None:
            skipped.append(f"{where}：现行状态“{row['status']}”认不出，跳过")
            continue
        std = bool(STANDARD_CODE.match(row["code"]))
        mode = MODES.get(row["mode"]) if row["mode"] else ("section" if std and row["license"] else
                                                          "catalog" if std else
                                                          "section" if re.match(r"^\s*NIST|^\s*SP\s*800", row["code"] or row["title"], re.I)
                                                          else "law")
        if mode is None:
            skipped.append(f"{where}：切分方式“{row['mode']}”认不出，跳过")
            continue
        if std and mode != "catalog" and not row["license"]:
            skipped.append(f"{where}：标准正文受版权保护，没填版权授权只能按条款目录（catalog）切，跳过")
            continue
        try:   # #498：行业取值不对时整份跳过说明，免得每条都被退回、核验只报 complete
            industries = labels.check_industries(
                [x for x in re.split(r"[,，、;；]", row["industries"]) if x.strip()] or [labels.GENERAL_INDUSTRY])
        except MetaError as ex:
            skipped.append(f"{where}：{ex}，跳过")
            continue
        version = row["version"] or (re.search(r"(\d{4})\s*$", row["code"]) or re.search(r"(\d{4})", row["published"])
                                     or re.search(r"(\d{4})", row["effective"]) or [None, "未注明"])[1]
        docs.append(Doc(file=row["file"], title=row["title"], code=row["code"], publisher=row["publisher"],
                        published=row["published"], effective=_parse_date(row["effective"]), status=status,
                        version=version, url=row["url"], mode=mode, domain=row["domain"] or "CMP",
                        industries=industries, replaced_by=row["replaced_by"], sha256=row["sha256"].lower(),
                        license=row["license"] if std else ""))
    return docs, skipped


# ---- 切分 ----

# #2038：网页版公文的页脚残留（打印本页、关闭窗口、留言咨询、分享到、扫码……），整行只由这些词组成的才去掉
_WEB_WORD = (r"(?:打印本页|打印本文|打印页面|打印|关闭本页|关闭窗口|关闭|返回顶部|返回|收藏|分享到|分享|字号|[大中小]"
             r"|扫一扫在手机(?:上)?(?:打开|查看)当前页|政策性文件留言咨询|留言咨询|我要纠错|【|】|\[|\]|[:：|｜/·\s])")
_WEB_RESIDUE = re.compile(rf"^(?:{_WEB_WORD})+$")


def _drop_web_residue(lines: list[str]) -> list[str]:
    return [ln for ln in lines if not (_WEB_RESIDUE.match(ln.strip()) and re.search(r"[一-鿿]{2}", ln))]


def _lines(doc: parse.ParsedDoc) -> list[str]:
    """正文行。PDF 去掉“— 5 —”“- 31 -”这类页码（公文版式页码常夹在行中间）。"""
    out: list[str] = []
    for s in doc.sections:
        if doc.kind in ("docx", "markdown") and s.heading:
            out.append(s.heading.split(" / ")[-1])
        out += [ln.strip() for ln in s.text.splitlines()]
    if doc.kind == "pdf":
        out = [_PAGE_NO.sub("", ln) for ln in _drop_cn_running(doc)]
    return _drop_web_residue([ln.lstrip("#").strip() for ln in out if ln.strip()])


def _drop_cn_running(doc: parse.ParsedDoc) -> list[str]:
    """#2527 D6：中文 PDF 每页重复的页眉页脚——同一行（数字归一，页码不同也算同一行）在 3 页以上的页首或页尾两行出现，
    去掉；条、章、项标题行不算。比照新加坡 _drop_running。返回去掉后的各行。"""
    pages = [[ln.strip() for ln in s.text.splitlines() if ln.strip()] for s in doc.sections]

    def norm(ln: str) -> str:
        return re.sub(r"\d+", "#", re.sub(r"\s+", "", ln))

    edge = [{norm(ln) for ln in pg[:2] + pg[-2:]} for pg in pages]
    count: dict[str, int] = {}
    for keys in edge:
        for k in keys:
            count[k] = count.get(k, 0) + 1
    out: list[str] = []
    for pg in pages:
        for i, ln in enumerate(pg):
            at_edge = i < 2 or i >= len(pg) - 2
            if (at_edge and len(pages) >= 3 and count.get(norm(ln), 0) >= 3
                    and not (_ARTICLE.match(ln) or _CHAPTER.match(ln) or _ITEM.match(ln))):
                continue
            out.append(ln)
    return out


def _drop_sign(body: list[str]) -> list[str]:
    """#2527 D5：law 方式最后一条后的成文日期行和日期前的落款机关（联合发文最多 3 行）剥掉，不并进最后一条；
    没有成文日期行不猜落款。比照 notice 方式的 _notice_parts。"""
    if not body or not _CN_DATE.match(body[-1]):
        return body
    body = body[:-1]
    for k in range(3):
        ln = body[-1] if body else ""
        if (ln and len(ln) <= 30 and not ln.endswith(_END) and not _ARTICLE.match(ln) and _ORG.search(ln)
                and (k == 0 or (len(ln) <= 12 and not re.search("[为于按应须将对的和与及，,]", ln)))):
            body = body[:-1]
        else:
            break
    return body


def _body(lines: list[str]) -> list[str]:
    """法规正文到“附件：××表”这类附件行为止：附件（审核表、指南）不并进最后一条，另按 item 切或不收；
    最后一条后的落款机关、成文日期也不并进（D5）。"""
    seen = False
    for i, ln in enumerate(lines):
        seen = seen or bool(_ARTICLE.match(ln))
        if seen and _APPENDIX.match(ln):
            return _drop_sign(lines[:i])
    return _drop_sign(lines) if seen else lines


def _join(lines: list[str]) -> str:
    """PDF 按行断开的中文正文拼回去：中文之间不加空格，西文之间加空格。"""
    text = ""
    for ln in lines:
        if text and re.search(r"[A-Za-z0-9,.;:)]$", text) and re.match(r"^[A-Za-z0-9(]", ln):
            text += " "
        text += ln
    return text.strip()


_XREF = ("规定", "所称", "所列", "的", "至", "、")      # 行首条号后紧跟这些词：引用前文条款，不是新条
_SENT_END = ("。", "；", "：", "！", "？", "」", "”")


def _cross_ref(prev: str | None, m: re.Match[str]) -> bool:
    """#2519 D1：行首“第三条规定的……”且上一行没以句末标点结尾，是上一条的续行（PDF 断行），不切条。"""
    return prev is not None and not prev.rstrip().endswith(_SENT_END) and m.group(3).startswith(_XREF)


def split_law(lines: list[str]) -> list[Piece]:
    pieces: list[Piece] = []
    context: dict[str, str] = {}
    buf: list[str] = []
    cur: tuple[int, int, str] | None = None     # (条号, 之几, 条款号原文)

    def flush() -> None:
        if cur is not None:
            n, sub, label = cur
            pieces.append(Piece(clause=label, key_part=f"{n}" + (f"-{sub}" if sub else ""), heading="",
                                text=_join(buf), context=" ".join(v for v in context.values() if v)))

    prev: str | None = None                     # 上一行正文（章节标题不算）
    for ln in lines:
        m = _ARTICLE.match(ln)
        if m and cur is not None and _cross_ref(prev, m):
            buf.append(ln)
            prev = ln
            continue
        if m:
            n, sub = cn_int(m.group(1)), cn_int(m.group(2)) if m.group(2) else 0
            last, last_sub = (cur[0], cur[1]) if cur else (0, 0)
            if n and ((n == last + 1 and not sub) or (n == last and sub == last_sub + 1)):
                flush()
                ch = ln.lstrip()[1 + len(m.group(1))]      # 条 或繁体 條
                cur = (n, sub, f"第{m.group(1)}{ch}" + (f"之{m.group(2)}" if m.group(2) else ""))
                buf = [m.group(3)] if m.group(3) else []
                prev = ln
                continue
        c = _CHAPTER.match(ln)
        if c and len(ln) <= 40 and not ln.endswith(("。", "；")):
            if c.group(2) == "章":
                context = {"章": f"第{c.group(1)}章 {c.group(3)}".strip(), "节": ""}
            else:
                context["节"] = f"第{c.group(1)}{c.group(2)} {c.group(3)}".strip()
            prev = None
            continue
        if cur is not None:
            buf.append(ln)
            prev = ln
    flush()
    return pieces


def split_items(lines: list[str]) -> list[Piece]:
    """附件、指引按“一、二、三”切（item）：项号从一起逐项递增，正文里的“（一）”“1.”不切。
    项的第一行是短标题（不以标点结尾，“一、特别重大事件”或“一、”下一行）的，作为本项标题。"""
    pieces: list[Piece] = []
    buf: list[str] = []
    cur = 0

    def flush() -> None:
        if not cur:
            return
        body, heading = list(buf), ""
        if len(body) > 1 and len(body[0]) <= 30 and not body[0].endswith(_END):
            heading = body.pop(0)                   # “一、特别重大事件”或“一、”下一行的短标题
        pieces.append(Piece(clause=_cn_label(cur), key_part=str(cur), heading=heading, text=_join(body)))

    for ln in lines:
        m = _ITEM.match(ln)
        if m and cn_int(m.group(1)) == cur + 1:
            flush()
            cur = cn_int(m.group(1))
            buf = [m.group(2)] if m.group(2) else []
            continue
        if cur:
            buf.append(ln)
    flush()
    return pieces


_SUB = re.compile(rf"^\s*[（(]([{_NUM}]+)[）)][\s　]*(.*)$")
_CN_DATE = re.compile(rf"^\s*(?:\d{{4}}|[{_NUM}]{{4}})\s*年\s*[{_NUM}\d]{{1,3}}\s*月\s*[{_NUM}\d]{{1,3}}\s*日\s*$")
_ATT_LIST = re.compile(r"^\s*附\s*件\s*[:：]")                      # 正文末的附件清单“附件：1.××表”
_ATT_HEAD = re.compile(rf"^\s*附\s*件\s*([{_NUM}\d]{{0,3}})\s*[:：]?\s*([^。；，:：]{{0,40}})$")


def _cn_sub(n: int) -> str:
    return f"（{_cn_label(n)[:-1]}）"


def _items_raw(lines: list[str]) -> list[tuple[int, list[str]]]:
    """按“一、”逐项递增切大项 [(项号, 行)]，项号行自带的正文算第一行；第一项之前的行不要。"""
    out: list[tuple[int, list[str]]] = []
    for ln in lines:
        m = _ITEM.match(ln)
        if m and cn_int(m.group(1)) == len(out) + 1:
            out.append((len(out) + 1, [m.group(2)] if m.group(2) else []))
        elif out:
            out[-1][1].append(ln)
    return out


def _item_pieces(lines: list[str], prefix: str = "", key_prefix: str = "") -> list[Piece]:
    """按“一、”切大项；大项下“（一）”从一起逐项递增的，再按“一、（一）”切，大项开头的引言单独一条。
    大项第一行是短标题（不以标点结尾）的作本项标题，与 split_items 同口径。"""
    out: list[Piece] = []
    for n, raw in _items_raw(lines):
        heading = raw.pop(0) if len(raw) > 1 and len(raw[0]) <= 30 and not raw[0].endswith(_END) else ""
        intro: list[str] = []
        subs: list[list[str]] = []
        for ln in raw:
            m = _SUB.match(ln)
            if m and cn_int(m.group(1)) == len(subs) + 1:
                subs.append([m.group(2)] if m.group(2) else [])
            elif subs:
                subs[-1].append(ln)
            else:
                intro.append(ln)
        label, key = f"{prefix}{_cn_label(n)}", f"{key_prefix}{n}"
        if intro or not subs:
            out.append(Piece(clause=label, key_part=key, heading=heading, text=_join(intro)))
        for k, buf in enumerate(subs, 1):
            # #2629：标题只取所属最近一级——小项有自己的短标题用它，没有的不借大项标题（大项标题进所在章节）
            own = buf.pop(0) if len(buf) > 1 and len(buf[0]) <= 30 and not buf[0].endswith(_END) else ""
            out.append(Piece(clause=f"{label}{_cn_sub(k)}", key_part=f"{key}-{k}", heading=own, text=_join(buf),
                             context=" ".join(x for x in (label, heading) if x) if heading else ""))
    return out


_ORG = re.compile(r"(局|部|委|办|厅|院|会|司|中心|公司|银行|集团|处|室|所|组|校|站)\s*(（[^）]*）)?$")


def _item_follows(rest: list[str], n: int) -> bool:
    """后文是否还有第 n 个大项（有则前面的日期行属正文）。"""
    for ln in rest:
        if _ATT_LIST.match(ln) or ((h := _ATT_HEAD.match(ln)) and h.group(1) and not h.group(2)):
            return False        # 到附件起点截断，附件里的“二、”不算正文
        if (m := _ITEM.match(ln)) and cn_int(m.group(1)) == n:
            return True
    return False


def _notice_parts(lines: list[str]) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """通知正文（到附件清单、落款日期或附件为止，去掉日期前的落款单位）和各附件 [(附件号, 行)]。
    正文里只认单独一行的“附件1”为附件起点（“附件2所列单位”是正文），落款之后“附件：××”也算。"""
    body: list[str] = []
    atts: list[tuple[str, list[str]]] = []
    state = "body"          # body 正文 → tail 附件清单与落款 → att 附件
    started = False         # 正文已到“一、”
    n_items = 0             # 正文已见的大项数
    for i, ln in enumerate(lines):
        h = None if _ATT_LIST.match(ln) and state != "tail" else _ATT_HEAD.match(ln)
        if h and (state == "tail" or (h.group(1) and (state == "att" or (started and not h.group(2))))):
            atts.append((str(cn_int(h.group(1)) or len(atts) + 1) if h.group(1) else str(len(atts) + 1),
                         [h.group(2)] if h.group(2) else []))
            state = "att"
        elif state == "body":
            # 大项内单独成行的日期（其后还有下一大项）是正文，不是落款
            is_date = bool(_CN_DATE.match(ln)) and not _item_follows(lines[i + 1:], n_items + 1)
            if started and (_ATT_LIST.match(ln) or is_date):
                if is_date:
                    for k in range(3):      # 日期前的落款单位（联合发文最多 3 行；短行、不以标点结尾、名称像单位）
                        if (len(body) >= 2 and len(body[-1]) <= 30 and not body[-1].endswith(_END)
                                and not _ITEM.match(body[-1]) and not _ITEM.match(body[-2])
                                and _ORG.search(body[-1])
                                and (k == 0 or (len(body[-1]) <= 12 and not re.search("[为于按应须将对的和与及，,]", body[-1])))):
                            body.pop()
                        else:
                            break
                state = "tail"
            else:
                body.append(ln)
                m = _ITEM.match(ln)
                started = started or bool(m)
                if m and cn_int(m.group(1)) == n_items + 1:
                    n_items += 1
        elif state == "att" and not _CN_DATE.match(ln):
            atts[-1][1].append(ln)
    return body, atts


def is_notice(lines: list[str]) -> bool:
    """通知类公文：正文有从“一、”起的大项、没有“第一条”。"""
    return not any(_ARTICLE.match(ln) for ln in lines) and bool(_items_raw(_notice_parts(lines)[0]))


def split_notice(lines: list[str]) -> list[Piece]:
    """#2038：通知类公文按中文序号切，附件按附件单独切（附件内有“一、”的再按项切，没有的整份一条）。"""
    body, atts = _notice_parts(lines)
    pieces = _item_pieces(body)
    for no, att in atts:
        if not att:
            continue
        title = att[0] if len(att) > 1 and len(att[0]) <= 40 and not att[0].endswith(_END) and not _ITEM.match(att[0]) else ""
        rest = att[1:] if title else att
        sub = _item_pieces(rest, prefix=f"附件{no} ", key_prefix=f"a{no}-")
        pieces += sub or [Piece(clause=f"附件{no}", key_part=f"a{no}", heading=title, text=_join(rest))]
    return pieces


_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩๐๑๒๓๔๕๖๗๘๙", "01234567890123456789")   # 阿拉伯、泰文数字
_FOREIGN = re.compile(r"^\s*(?:(Article|ARTICLE|Artigo|ARTIGO|Art\.|Section|SECTION|Sec\.|Pasal|PASAL|Điều|ĐIỀU|มาตรา|المادة|مادة)\s*"
                      r"\(?\s*([Pp]remier|PREMIER|1er|[0-9٠-٩๐-๙]{1,3}(?:[A-Z]{1,2}(?![A-Za-z]))?)\s*\)?(?:\.?\s*º|\.?\s*°|\.?ª)?\s*[.:\-–—]*\s*(.*)$"
                      r"|([0-9]{1,3}(?:[A-Z]{1,2})?)\s*\.\s*(?:[—–-]\s*)?(\(1\)\s*.*|[A-Z(“\"‘\[一-鿿《「（].*)$)")
_FOREIGN_END = re.compile(r"^\s*(?:(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH|ELEVENTH|TWELFTH)\s+)?(SCHEDULES?|Schedules?|ANNEX(?:E|ES)?|Annex(?:e|es)?|ANEXOS?|Anexos?)\b[\s:—–-]*\S{0,60}$")


_PART = re.compile(r"^\s*(PART|Part)\s+([0-9]{1,3}[A-Z]{0,2}|[IVXLC]{1,6})\b\s*[.:—–-]?\s*(.*)$")
_PART_NOTE = re.compile(r"^\s*\((?:PART|Part)\s+\S+\s.*\)\s*$")
_SMALL = {"of", "and", "the", "to", "for", "in", "on", "by", "or", "a", "an", "with", "without", "under", "from", "into"}


def _title_like(s: str) -> bool:
    """大标题：全大写，或每个实词首字母大写；句号、分号结尾的是正文。"""
    s = s.strip()
    if not s or len(s) > 160 or s.endswith((".", ";", ",", ":")):
        return False
    if not re.search(r"[a-z]", s):
        return True
    return all(w[0].isupper() or w in _SMALL or not w[0].isalpha() for w in s.split())


def _drop_parts(lines: list[str]) -> list[str]:
    """PART 大标题（新加坡写成一行“PART 6A NOTIFICATION …”，香港分两行“Part 6A”+ 标题，再跟“(Part 6A added …)”）是边界不是正文，去掉。"""
    out: list[str] = []
    skip_title = False
    for ln in lines:
        if skip_title:
            skip_title = False
            # 单独一行的“Part 7”后面紧跟的是本 Part 标题（不是条文、不以标点结尾）
            if not _FOREIGN.match(ln) and len(ln.strip()) <= 160 and not ln.rstrip().endswith((".", ";", ",", ":")):
                continue
        if _PART_NOTE.match(ln):
            continue
        m = _PART.match(ln)
        if m and (not m.group(3) or _title_like(m.group(3))):
            skip_title = not m.group(3)
            continue
        out.append(ln)
    return out


# #1617：新加坡 SSO 等在线法规库 PDF 的页眉页脚（版本说明、版次、页码、打印日期、网站名、版权）
_SSO_FOOTER = re.compile(r"Informal Consolidation|Singapore Statutes Online|^\s*PDF created date|^\s*Printed on\b"
                         r"|^\s*Current version as at\b|^\s*(?:©|\(c\)\s|Copyright\b)|^\s*\[?\d{4}\s+Ed\.\]?\s*$|^\s*\d{1,4}\s*$", re.I)


def _drop_running(lines: list[str]) -> list[str]:
    """去掉页眉页脚：SSO 页脚按行规则；同一短标题行出现 3 次以上（每页页眉的法规名）也去掉。"""
    lines = [ln for ln in lines if not _SSO_FOOTER.search(ln)]
    count: dict[str, int] = {}
    for ln in lines:
        count[ln.strip()] = count.get(ln.strip(), 0) + 1
    return [ln for ln in lines if not (count[ln.strip()] >= 3 and len(ln.strip()) >= 8 and _title_like(ln)
                                       and not _FOREIGN.match(ln))]


def _lead_title(ln: str) -> bool:
    """条号前一行的短标题（SSO 版式“Appointment of Commissioner”换行后才是“5.—(1)”）。"""
    s = ln.strip()
    return (3 <= len(s) <= 100 and len(s.split()) <= 12 and s[0].isalpha() and s[0].isupper()
            and not s.endswith((".", ";", ",", ":")) and not _FOREIGN.match(s))


_STOPS = (".", ";", ",", ":")


def _pop_title(buf: list[str], own: int) -> str:
    """#1617/#1694：上一条块尾的短标题属于下一条，长标题可能折成两行（第二行小写开头），从 buf 取走。
    标题之前一行须已断句，正文折行的短行（“Agency”）不当标题；条号行本身的正文（前 own 行）不算。"""
    for k in (1, 2):
        if len(buf) - k < own:
            break
        tail = [ln.strip() for ln in buf[len(buf) - k:]]
        head = " ".join(tail)
        if k == 1 and not _lead_title(head):
            continue
        if k == 2 and not (_lead_title(tail[0]) and tail[1][:1].islower() and not tail[1].endswith(_STOPS)
                           and len(head) <= 240 and len(head.split()) <= 30):
            continue
        if len(buf) == k or buf[-k - 1].rstrip().endswith((".", ";", ":", "]", ")", "—")):
            del buf[-k:]
            return head
    return ""


def _foreign_id(m: re.Match[str]) -> tuple[int, str]:
    """条号和字母后缀：新加坡等修正插入的条文写作“15A.”“26B.”，排在 15、26 之后。"""
    raw = m.group(2) or m.group(4) or ""
    if raw.lower() in ("premier", "1er"):
        return 1, ""
    n = re.match(r"([0-9٠-٩๐-๙]+)([A-Z]*)$", raw)
    return (int(n.group(1).translate(_AR_DIGITS)), n.group(2)) if n else (0, "")


def _foreign_no(m: re.Match[str]) -> int:
    return _foreign_id(m)[0]


def _follows(nxt: tuple[int, str], cur: tuple[int, str]) -> bool:
    """下一条：条号加 1 且不带后缀，或同一条号、后缀往后排（15 → 15A → 15B）。"""
    n, suf = nxt
    if not suf:
        return n == cur[0] + 1
    return n == cur[0] and cur[0] > 0 and (len(suf), suf) > (len(cur[1]), cur[1])


def _score(pieces: list[Piece]) -> tuple[int, int]:
    """目录那一遍每条只有标题、整篇正文并进最后一条：先比有正文（不少于 40 字）的条数，再比正文字数（每条按入库上限计）。"""
    return (sum(len(p.text) >= 40 for p in pieces), sum(min(len(p.text), MAX_CLAUSE_CHARS) for p in pieces))


def split_articles(lines: list[str]) -> list[Piece]:
    """境外法律按条（article）。条号逐条递增；从每个条号为 1 的行各起一遍，取正文最多的结果。"""
    cut = len(lines)
    for i, ln in enumerate(lines):
        if i > len(lines) // 2 and _FOREIGN_END.match(ln):
            cut = i
            break
    lines = _drop_running(_drop_parts(lines[:cut]))
    word = "Article"
    joined = " ".join(lines[:2000])
    if len(re.findall(r"\bsection\b", joined, re.I)) > len(re.findall(r"\barticle\b", joined, re.I)):
        word = "Section"
    starts = [i for i, ln in enumerate(lines) if (m := _FOREIGN.match(ln)) and _foreign_no(m) == 1]
    best: list[Piece] = []
    for start in starts:
        pieces: list[Piece] = []
        buf: list[str] = []
        cur, label, title, own = (0, ""), "", "", 0
        nxt_title = lines[start - 1].strip() if start and _lead_title(lines[start - 1]) else ""

        def flush() -> None:
            if cur[0]:
                pieces.append(Piece(clause=label, key_part=f"{cur[0]}{cur[1].lower()}", heading=title,
                                    text=_join(buf)))

        for ln in lines[start:]:
            m = _FOREIGN.match(ln)
            if m and _follows(_foreign_id(m), cur):
                if cur[0]:     # #1617：上一条块尾的短标题属于本条（条号行本身的正文不算）
                    nxt_title = _pop_title(buf, own)
                flush()
                title, nxt_title = nxt_title, ""
                cur = _foreign_id(m)
                no = f"{cur[0]}{cur[1]}"
                if m.group(1):
                    w = {"ARTICLE": "Article", "ARTIGO": "Artigo", "Art.": "Article", "SECTION": "Section",
                         "Sec.": "Section", "PASAL": "Pasal", "ĐIỀU": "Điều",
                         "مادة": "المادة"}.get(m.group(1), m.group(1))
                    label = f"{w} {no}" + (".º" if w == "Artigo" else "")
                    rest = m.group(3)
                else:
                    label, rest = f"{word} {no}", m.group(5)
                buf = [rest] if rest else []
                own = len(buf)
                continue
            if cur[0]:
                buf.append(ln)
        flush()
        if _score(pieces) > _score(best):
            best = pieces
    return best


_END = ("。", "；", "，", "：", ":", ";", ",", ".")


def _cn_label(n: int) -> str:
    """1 → 一、，13 → 十三、（条目里显示原文项号）。"""
    digits = "零一二三四五六七八九"
    if n < 10:
        s = digits[n]
    elif n < 20:
        s = "十" + (digits[n % 10] if n % 10 else "")
    else:
        s = digits[n // 10] + "十" + (digits[n % 10] if n % 10 else "")
    return s + "、"


def _heading(ln: str) -> tuple[str, str] | None:
    m = _CONTROL.match(ln)
    if m:
        return m.group(1), m.group(2).strip()
    m = _FRAMEWORK_ID.match(ln)
    if m:
        return m.group(1), m.group(2).strip()[:80]
    m = _BACK_MATTER.match(ln)
    if m and not _TOC_LINE.search(ln):
        return (m.group(1), "") if m.group(1) else (m.group(2), m.group(3).strip())
    m = _NUMBERED.match(ln) or _NUMBERED_DOT.match(ln)
    if m and not ln.endswith(("。", "；", "，", ".", ";", ",")) and not _TOC_LINE.search(ln):
        return m.group(1), m.group(2).strip()
    return None


def _std_no(ln: str) -> str:
    """多级条款号规整成“8.1.5.2 标题”：全角转半角、去掉点两侧空格、编号与中文标题之间补空格；不像多级条款号的行原样返回。"""
    t = ln.translate(_WIDE_NUM)
    m = _LOOSE_NO.match(t)
    if not m:
        return ln
    rest = t[m.end():]
    return re.sub(r"\s+", "", m.group(1)) + (" " + rest if rest else "")


REF_HEADS = ("References", "Bibliography")
_REF_NO = re.compile(r"^\s*(?:\[(\d{1,4})\]|(\d{1,4})\.\s)")
_PAGE_ONLY = re.compile(r"^\s*\d{1,4}\s*$")


def _ref_entries(buf: list[str]) -> list[str]:
    """#1694：参考文献段按编号条目（[n] 或 n.）整条切开，编号须逐条递增（折行里的“14. …”不算新条）；
    页码行、段内重复 3 次以上的页眉页脚行去掉。每条拼成一行返回。"""
    count: dict[str, int] = {}
    for ln in buf:
        count[ln.strip()] = count.get(ln.strip(), 0) + 1
    out: list[list[str]] = []
    last = 0
    for ln in buf:
        if _PAGE_ONLY.match(ln) or count[ln.strip()] >= 3:
            continue
        m = _REF_NO.match(ln)
        n = int(m.group(1) or m.group(2)) if m else -1
        if n == last + 1 or not out:     # 编号前的说明文字单独一条
            out.append([ln])
            last = max(n, 0)
        else:
            out[-1].append(ln)
    return [_join(x) for x in out]


def split_sections(lines: list[str], with_text: bool) -> list[Piece]:
    """按控制号或编号标题切。同一编号只取第一次出现（目录页、页眉重复的跳过）。
    #1120：标准条款号先规整（_std_no）；只有编号的行与下一行标题合成一行再判。"""
    pieces: list[Piece] = []
    seen: set[str] = set()
    buf: list[str] = []
    cur: Piece | None = None
    def close(c: Piece) -> None:
        # #1694：参考文献一条一行，分段时整条切，不跨条、不截断首尾
        c.text = ("\n".join(_ref_entries(buf)) if c.clause in REF_HEADS else _join(buf)) if with_text else ""
        # 框架编号（CSF 子类等）的条文常常整句都在标题行里：正文为空时以标题行为正文，不丢条目
        if with_text and not c.text and _FRAMEWORK_ID.match(f"{c.clause}: {c.heading}"):
            c.text = c.heading
        pieces.append(c)

    skip = False
    for i, ln in enumerate(lines):
        if skip:
            skip = False
            continue
        h = _heading(ln) or _heading(_std_no(ln))
        if h and cur is not None and cur.clause in REF_HEADS and not _BACK_MATTER.match(ln):
            h = None         # 参考文献段内“14. Smith …”不另起章节，只有附录或另一参考文献段能结束它
        if h is None and _BARE_NO.match(no := _std_no(ln)) and i + 1 < len(lines):
            h = _heading(f"{no} {lines[i + 1].strip()}")
            skip = h is not None and h[0] not in seen
        if h and h[0] not in seen:
            if cur is not None:
                close(cur)
            seen.add(h[0])
            cur = Piece(clause=h[0], key_part=re.sub(r"[^a-z0-9]+", "-", h[0].lower()).strip("-"), heading=h[1],
                        text="")
            buf = []
        elif cur is not None and with_text:
            buf.append(ln)
    if cur is not None:
        close(cur)
    return pieces


def src_key(ref_document: str, part: str) -> str:
    """依据原文条目的 key：src-<文件名哈希>-<条号>。B8 引用校验按同一规则由文件名和条号找条款。"""
    h = hashlib.sha256(ref_document[:200].encode("utf-8")).hexdigest()[:8]
    return f"src-{h}-{part}"[:64].rstrip("-")


def _key(d: Doc, part: str) -> str:
    return src_key(d.title, part)


def to_entry(d: Doc, p: Piece, ocr: bool = False) -> Entry:
    """ocr：原件来自文字识别（A50），来源说明标“文字识别”。"""
    head = f"{p.clause} {p.heading}".strip()
    # 标准条款号前带标准号：条款号 8.1.4.1 形似 IP，机密级检测据“GB/T ××× 8.1.4.1”认作条款号
    shown = f"{d.code} {head}" if d.mode not in ("law", "item", "article", "notice") and d.code else head
    text = CATALOG_NOTE if d.mode == "catalog" else p.text[:MAX_CLAUSE_CHARS]
    body = f"## {shown}\n\n{text}" + (f"\n\n{LICENSED_NOTE}" if d.license and d.mode != "catalog" else "")
    label = "公司授权标准" if d.license else "公开资料"
    detail = " ".join(x for x in (f"{label}（文字识别）：" if ocr else f"{label}：", d.publisher, d.code,
                                  f"授权 {d.license}" if d.license else "", d.url) if x).replace("： ", "：")
    summary = " ".join(x for x in (d.title, d.code, p.context, head) if x)
    e = Entry(key=_key(d, p.key_part),
              meta=ItemMeta(layer="L4", domain=d.domain, product="GEN", doc_type="SRC", stage="通用",
                            capabilities=["管理"], industries=d.industries),
              content=VersionContent(title=f"{d.title} {shown}"[:200], body=body, source_type="public",
                                     source_detail=detail[:300], summary=summary[:1000], ref_document=d.title[:200],
                                     ref_version=(d.version or "未注明")[:64], ref_status=REFERENCE if codeless(d) else d.status, ref_code=d.code[:100],
                                     ref_replaced_by=d.replaced_by[:200], effective_date=d.effective))
    return parse_entry(format_entry(e))        # 走一遍条目文件格式，保证 kb-import 能原样读回


def split_refs(text: str, size: int = MAX_CLAUSE_CHARS) -> list[str]:
    """参考文献（一条一行）整条凑段，每段不超过 size；单条超长时才在句末切。"""
    parts: list[str] = []
    cur = ""
    for ref in text.split("\n"):
        if cur and len(cur) + 1 + len(ref) > size:
            parts.append(cur)
            cur = ""
        if len(ref) > size:
            parts += split_long(ref, size)
        else:
            cur = f"{cur}\n{ref}" if cur else ref
    return [*parts, cur] if cur else parts


def split_long(text: str, size: int = MAX_CLAUSE_CHARS) -> list[str]:
    """超过 size 的正文在句末处切成几段，每段不超过 size；没有句末可切时硬切。"""
    parts: list[str] = []
    while len(text) > size:
        # #2629：续段不在句中截断——取 size 内最后一个句末，没有句末取最后一个逗号，都没有才硬切
        cut = max((m.start() for m in _SENTENCE_END.finditer(text, 0, size + 1) if m.start() > 0), default=0) \
            or max((m.end() for m in _COMMA.finditer(text, 0, size)), default=0) or size
        parts.append(text[:cut].strip())
        text = text[cut:].strip()
    return [*parts, text] if text else parts


def _split_piece(p: Piece) -> list[Piece]:
    """第一部分沿用原 key（引用校验照旧能找到），其后为 <条号>-p2、-p3，标题加“（续 n）”。"""
    return [Piece(clause=p.clause, key_part=p.key_part if i == 1 else f"{p.key_part}-p{i}",
                  heading=p.heading if i == 1 else f"{p.heading}（续 {i}）", text=t, context=p.context)
            for i, t in enumerate((split_refs if p.clause in REF_HEADS else split_long)(p.text) or [p.text], 1)]


# ---- #2629 起草侧硬边界校验（#2609 驳回取数：串条、截断、标题错配） ----

HARD_MODES = ("law", "item", "notice")          # 按“条 / 项 / 款”硬边界切的方式；标准、NIST、境外法律不在此列
MISMATCH = "标题号与正文首个条号不符（程序校验，#2629），不入库"
_OPEN_END = re.compile(r"[，、,]$")   # 正文末尾是逗号、顿号：句子没完（汉字结尾的短项如“报送对象为安全小组”是正常写法，#2060）
_LEAD_NO = (("条", re.compile(rf"^\s*第([{_NUM}\d]+)[条條]")), ("项", re.compile(rf"^\s*([{_NUM}]+)、")),
            ("款", re.compile(rf"^\s*[（(]([{_NUM}]+)[）)]")))


def _last_no(clause: str) -> tuple[str, int] | None:
    """条款号最末一级：“第五条”→(条,5)，“六、”→(项,6)，“六、（五）”→(款,5)；认不出返回 None。"""
    for kind, rx in (("款", re.compile(rf"[（(]([{_NUM}]+)[）)]$")), ("条", re.compile(rf"第([{_NUM}\d]+)[条條](?:之.*)?$")),
                     ("项", re.compile(rf"(?:^|\s)([{_NUM}]+)、$"))):
        if m := rx.search(clause.strip()):
            return kind, cn_int(m.group(1))
    return None


def clause_matches(p: Piece) -> bool:
    """标题号 = 正文首个条号：正文开头若带同一级的条号，必须与本条一致（不一致是串条，上一条或下一条的正文切进来了）。"""
    own = _last_no(p.clause)
    if own is None:
        return True
    for kind, rx in _LEAD_NO:
        if kind == own[0] and (m := rx.match(p.text)):
            return cn_int(m.group(1)) == own[1]
    return True


def mend(pieces: list[Piece]) -> list[Piece]:
    """正文末尾是逗号、顿号（句中截断）的，把下一段并进来重切：下一段多半是断行被误认成新条（#2629，取代 #2527 D4 只记数）。
    并入后下一段的条号不再单列，连续性核验会标出，照常交 Agent 补全或转人工，不在句中截断入库。"""
    out: list[Piece] = []
    for p in pieces:
        last = out[-1] if out else None
        if last is not None and last.text and p.text and _OPEN_END.search(last.text):
            out[-1] = replace(last, text=f"{last.text}{p.clause}{p.heading}{p.text}")
            continue
        out.append(p)
    return out


def split_doc(d: Doc, data: bytes) -> tuple[list[Entry], list[tuple[str, str]], str]:
    """返回 (条目, [(key, 退回原因)], 说明)。"""
    lines = _lines(parse.parse(d.file, data))
    is_ocr = parse.ocr_confidence(data) is not None
    fallback = ""
    if d.mode == "law":
        pieces = split_law(_body(lines))
        if not pieces and is_notice(lines):       # #2038：通知类公文没有“第 X 条”，按中文序号切，不落到 article
            pieces = split_notice(lines)
            d, fallback = replace(d, mode="notice"), "已按通知类公文 notice 方式切分"
        elif not pieces and (pieces := split_articles(lines)):    # #1832：切分方式留空默认 law，境外法律改按 article
            d, fallback = replace(d, mode="article"), "已按境外法律 article 方式切分"
    elif d.mode == "item":
        pieces = split_items(lines)
    elif d.mode == "article":
        pieces = split_articles(lines)
    elif d.mode == "notice":
        pieces = split_notice(lines)
    else:
        pieces = split_sections(lines, with_text=d.mode == "section")
    entries: list[Entry] = []
    rejected: list[tuple[str, str]] = []
    seen: set[str] = set()
    if d.mode in HARD_MODES:
        pieces = mend(pieces)
    for p in [q for p in pieces for q in _split_piece(p)]:
        if d.mode != "catalog" and not p.text:
            continue
        if d.mode in HARD_MODES and not clause_matches(p):
            rejected.append((_key(d, p.key_part), MISMATCH))
            continue
        try:
            e = to_entry(d, p, ocr=is_ocr)
        except EntryError as ex:
            rejected.append((_key(d, p.key_part), str(ex)))
            continue
        if e.key in seen:
            continue
        seen.add(e.key)
        g = guard.check("\n".join((e.content.title, e.content.summary, e.content.body)))
        if g.blocked:
            rejected.append((e.key, f"命中机密级检测（{'、'.join(sorted({f.label for f in g.findings}))}）"))
            continue
        entries.append(e)
    note = fallback if pieces else "没有切出条款：可能是扫描件，或切分方式不对（法规用 law，境外法律用 article，标准用 catalog，NIST 用 section）"
    return entries, rejected, note


# ---- 核验（二期 B10） ----

VERIFY_RULES = {
    "official_source": "原网址在来源登记表正式来源（即采集机白名单）之下",
    "sha256": "清单写了原件 sha256，与文件一致",
    "code": "清单写了文号或标准号",
    "complete": "切出了条款（机密级检测退回的条款不入库，单列）",
    "continuous": "法规条号从第一条起连续、附件项号从一起连续，没有漏切",
    "timely": "现行有效：已施行（施行日期不晚于今天）且没有废止、被替代（三期 B20；不满足的转人工确认）",
    "ocr_confidence": "不是文字识别件，或文字识别平均置信度不低于 KB_OCR_MIN_CONFIDENCE（四期 A50；低的转人工核对）",
}
# #2186（负责人 12-25 拍板 1）：官方来源白名单只有一份——来源登记表里正式（active）的来源网址，
# 即采集机派发白名单（gap_pool.whitelist / acquisition.in_whitelist 同一口径）；不再硬编码域名。
# 新官方网站先登记来源（kb-source-add → 负责人或规则转正式），平台核验与采集机同时生效。
_WHITELIST: ContextVar[tuple[str, ...] | None] = ContextVar("kb_official_whitelist", default=None)


@contextmanager
def official_whitelist(urls: tuple[str, ...] | list[str]) -> Iterator[None]:
    """在这一段里用给定白名单（同一会话批量核验时先查一次库）。"""
    token = _WHITELIST.set(tuple(urls))
    try:
        yield
    finally:
        _WHITELIST.reset(token)


def _registry_whitelist() -> tuple[str, ...]:
    from ..core.db import SessionLocal
    from .gap_pool import whitelist

    with SessionLocal() as db:
        return whitelist(db)


def official_whitelist_urls() -> tuple[str, ...]:
    wl = _WHITELIST.get()
    return _registry_whitelist() if wl is None else wl


def official_hosts(exclude: str = "") -> tuple[str, ...]:
    """exclude：不算这一条正式来源网址（来源登记表判某来源本身时用，防自证）。"""
    from urllib.parse import urlsplit

    out = []
    for u in official_whitelist_urls():
        if exclude and u.strip() == exclude.strip():
            continue
        try:
            h = (urlsplit(u.strip()).hostname or "").lower()
        except ValueError:
            continue
        if h:
            out.append(h)
    return tuple(dict.fromkeys(out))


def is_official(url: str, exclude: str = "") -> bool:
    """原网址的主机是某个正式来源的主机或其子域名（与 compliance_auto.whitelisted 同按主机认）。"""
    from urllib.parse import urlsplit

    try:
        u = urlsplit(url.strip())
        host = (u.hostname or "").lower()
    except ValueError:
        return False
    return (u.scheme in ("http", "https") and bool(host)
            and any(host == h or host.endswith("." + h) for h in official_hosts(exclude)))


def _law_versioned(d: Doc) -> bool:
    """法律文号可空（#1288）：原件不载主席令号，须以通过日期（+ 最新修正日期）作版本标识，与依据原文初审同口径。"""
    from .prereview import is_law

    return is_law(d.title) and "通过" in d.version


# ---- 无文号公开资料（六期 B87，决策记录 2026-12-12，负责人 12-24 C1） ----

REFERENCE = "reference"           # ref_status：参考，不作现行依据
CODELESS_KINDS = ("指南", "白皮书", "研究报告", "通知", "征求意见稿")
_STD_TITLE = re.compile(r"^\s*(信息安全技术|网络安全技术|数据安全技术|信息技术|密码技术)[\s　]")
_QUOTED = re.compile(r"《([^《》]+)》")
_FORWARD = re.compile(r"印发|转发|发布|颁布|公布|下发")
_RULE_DOC = re.compile(r"法律|法规|条例|办法|规定|细则|规则|标准|规范|决定|(?<!方)法(?=的通知|$)")
_STD_HEAD = re.compile(r"(国家|行业|地方|团体)标准|(?<![A-Za-z])ICS\s*\d")


def codeless(d: Doc) -> bool:
    return d.code_exempt and not d.code.strip()


def codeless_kind(title: str) -> str:
    """可豁免文号的类别（指南、白皮书、研究报告、无号通知、征求意见稿）；法律、国标式命名的不算。"""
    from .prereview import is_law

    title = title or ""
    if is_law(title) or _STD_TITLE.match(title):
        return ""
    inner = _QUOTED.findall(title)
    if inner:                           # #2131：印发、转发《××》的按书名号内文件判断，全部可豁免才算
        kinds = [codeless_kind(t) for t in inner]
        return kinds[0] if all(kinds) else ""
    kind = next((k for k in CODELESS_KINDS if k in title), "")
    if kind == "通知" and _FORWARD.search(title) and _RULE_DOC.search(title):
        return ""                       # #2131：无书名号的“关于印发××办法的通知”“关于发布××标准的通知”不算无号通知
    return kind


def _date_located(d: Doc, text: str) -> bool:
    from .source_fill import _norm, date_in_text

    if d.effective is not None and date_in_text(d.effective, text):
        return True
    p = d.published.strip()
    if not p:
        return False
    try:
        return date_in_text(date.fromisoformat(p), text)
    except ValueError:
        return _norm(p) in _norm(text)


def codeless_ok(d: Doc, text: str) -> bool:
    """无文号公开资料豁免文号：Agent 明确答原文没有文号，程序复核标题、文件名、正文开头确实抽不到文号或标准号，
    不是标准（国标、行标、地标必有标准号），且发布机关非空、日期（发布或施行）原文能定位、来源网址在白名单。"""
    from . import doc_code

    head = text[:doc_code.HEAD_CHARS]
    return (codeless(d) and bool(codeless_kind(d.title)) and d.mode != "catalog" and not _STD_HEAD.search(head)
            and bool(d.publisher.strip()) and _date_located(d, text) and is_official(d.url)
            and not doc_code.extract_code(d.title, text, d.file))


def verify(d: Doc, data: bytes, entries: list[Entry], rejected: list[tuple[str, str]]) -> list[str]:
    """返回核验没通过的规则。全部通过（空列表）才能由平台自动发布。"""
    failed: list[str] = []
    lines = _lines(parse.parse(d.file, data))
    if not is_official(d.url):
        failed.append("official_source")
    if not d.sha256 or hashlib.sha256(data).hexdigest() != d.sha256:
        failed.append("sha256")
    if not d.code.strip() and not _law_versioned(d) and not codeless_ok(d, "\n".join(lines)):
        failed.append("code")
    if not entries:
        failed.append("complete")
    if d.status != "current" or (d.effective is not None and d.effective > date.today()):
        failed.append("timely")
    conf = parse.ocr_confidence(data)
    if conf is not None and conf < ocr.min_confidence():
        failed.append("ocr_confidence")
    if d.mode == "notice" or (d.mode == "law" and is_notice(lines)):
        got = {e.key for e in entries} | {k for k, _ in rejected}      # 每个大项都切出来了（本身或其下第一小项）
        for n, _ in _items_raw(_notice_parts(lines)[0]):
            if not {_key(d, str(n)), _key(d, f"{n}-1")} & got:
                failed.append("continuous")
                break
    elif d.mode == "law":
        got = {e.key for e in entries} | {k for k, _ in rejected}      # 退回的条款也算切出来了
        seen: set[str] = set()
        prev: str | None = None
        for ln in _body(lines):
            m = _ARTICLE.match(ln)
            if m and cn_int(m.group(1)) and not _cross_ref(prev, m):
                part = f"{cn_int(m.group(1))}" + (f"-{cn_int(m.group(2))}" if m.group(2) else "")
                # 行首像条号却没切出来（漏切、跳号），或同一条号行首出现两次（#2519 D2：引用句被误切）
                if _key(d, part) not in got or part in seen:
                    failed.append("continuous")
                    break
                seen.add(part)
            prev = None if _CHAPTER.match(ln) and len(ln) <= 40 else ln
    elif d.mode == "item":
        got = {e.key for e in entries} | {k for k, _ in rejected}      # 退回的条款也算切出来了
        for ln in _lines(parse.parse(d.file, data)):
            m = _ITEM.match(ln)
            if m and cn_int(m.group(1)) and _key(d, str(cn_int(m.group(1)))) not in got:
                failed.append("continuous")
                break
    return failed


def cut_tail(text: str) -> bool:
    """#2527 D4：条文末不是句末标点（。；：等，外文 .;:）——截断的迹象。"""
    text = text.rstrip()
    return bool(text) and not text.endswith(_SENT_END + (".", ";", ":", "!", "?"))


def truncated(entries: list[Entry]) -> int:
    """条文末不是句末标点的条数（只记数，不拦发布）。"""
    return sum(cut_tail(e.content.body.split("\n\n", 1)[-1].removesuffix(LICENSED_NOTE)) for e in entries)


def split_all(manifest: Path, src_dir: Path, out_dir: Path) -> SplitReport:
    docs, skipped = read_manifest(manifest.read_bytes())
    report = SplitReport(skipped=skipped)
    out_dir.mkdir(parents=True, exist_ok=True)
    rej_dir = out_dir / "_rejected"
    for d in docs:
        r = DocResult(file=d.file, title=d.title, mode=d.mode)
        report.docs.append(r)
        f = src_dir / d.file
        if not f.is_file():
            r.message = "文件不存在"
            continue
        data = f.read_bytes()
        try:
            entries, rejected, r.message = split_doc(d, data)
        except parse.ParseError as e:
            r.message = str(e)
            r.failed = ["complete"]
            continue
        r.failed = verify(d, data, entries, rejected)
        if d.mode in ("law", "item", "notice"):
            r.truncated = truncated(entries)
        for e in entries:
            (out_dir / f"{e.key}.md").write_text(format_entry(e), encoding="utf-8")
        if rejected:
            rej_dir.mkdir(exist_ok=True)
            for key, why in rejected:
                (rej_dir / f"{key}.txt").write_text(f"{d.title}\n退回原因：{why}\n", encoding="utf-8")
        r.entries, r.rejected = len(entries), len(rejected)
    (out_dir / "_report.json").write_text(json.dumps(report.to_json(), ensure_ascii=False, indent=1),
                                          encoding="utf-8")
    return report
