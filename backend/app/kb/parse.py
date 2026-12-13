"""投料解析：把 Word / PDF / Markdown / 网页 / 文本解析成“章节 + 正文”，再切成检索用的片段。

- 只在本地解析，不联网；不执行文件中的宏、不加载外部引用。
- 入口清洗（四期 B42 投毒防护第②层）：只取可见正文——Word 的隐藏文字（w:vanish）、修订删除、批注、文档属性不取；
  Markdown 的 HTML 注释、网页的注释和隐藏元素（hidden、display:none 等）去掉；零宽、方向控制等不可见格式字符去掉。去掉的段数记在 ParsedDoc.hidden，只记个数。
- 文件类型以内容判断（文件头），扩展名只作参考：.docx 必须是 zip、PDF 必须以 %PDF 开头、文本必须能按 UTF-8 解码。
- 网页（.html/.htm）用标准库 html.parser 去标签取正文，丢弃脚本、样式、导航、页头页脚；h1～h6 作章节标题。
- 四期 A49：只设所有者口令（无打开口令）的 PDF 先用空口令解开再解析；Excel（.xlsx，标准库读，每个工作表一节、每行一段，
  公式只取缓存值，带宏拒收）；PowerPoint（.pptx，每页一节，取文本框、表格、备注，隐藏页不取）；OSCAL catalog JSON（每个控制项一节）。
- 扫描件（PDF 每页几乎没有文字）与图片（.png/.jpg）：四期 A50 起本地离线文字识别（ocr.py，Tesseract），ParsedDoc.ocr 标记、
  ocr_confidence 记平均置信度；引擎缺失或 KB_OCR_ENABLED=false 时仍拒收，提示提供文字版。
  allow_ocr=False 时（投料入口同步检查）遇到要识别的文件抛 NeedsOcr，由后台任务再识别。
- 解析结果只给调用方，不写日志；出错时只抛 ParseError 的安全说明，不带文件内容。
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from xml.etree import ElementTree as ET
from xml.parsers import expat
from html.parser import HTMLParser
from dataclasses import asdict, dataclass, field, replace

MAX_CHARS = 2_000_000                  # 解析后正文上限
MAX_PDF_PAGES = 500
SCANNED_CHARS_PER_PAGE = 30            # 平均每页少于这么多字，视为扫描件
_UNREADABLE = re.compile(r"\s|/G[0-9A-Fa-f]{2,4}|�")   # #871 字形码、替换符不算可读字


def readable_chars(text: str) -> int:
    """真文字数（#949）：只数字母和汉字；数字、标点、目录点线不算，方正字库替身字（U+7280–U+72FF，实为拉丁字母）不算。"""
    return sum(c.isalpha() and not 0x7280 <= ord(c) <= 0x72FF for c in _UNREADABLE.sub("", text))


CHUNK_CHARS = 800                      # 检索片段目标长度
CHUNK_OVERLAP = 100

EXTENSIONS = {".docx": "docx", ".pdf": "pdf", ".md": "markdown", ".markdown": "markdown", ".txt": "text",
              ".html": "html", ".htm": "html", ".xlsx": "xlsx", ".pptx": "pptx", ".json": "oscal",
              ".png": "image", ".jpg": "image", ".jpeg": "image"}
IMAGE_MAGIC = (bytes.fromhex("89504e470d0a1a0a"), bytes.fromhex("ffd8ff"))   # PNG、JPEG 文件头
ZIP_PART = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}
KINDS_MSG = ("Word（.docx）、PDF、Excel（.xlsx）、PowerPoint（.pptx）、OSCAL 控制框架（.json）、"
             "Markdown（.md）、网页（.html）、纯文本（.txt）和图片（.png、.jpg，文字识别）")


def max_bytes() -> int:
    """单个文件上限（#921 读 KB_PARSE_MAX_MB，默认 20，最多 50 即 nginx 上限）。"""
    from ..core.config import get_settings
    return get_settings().kb_parse_max_mb * 1024 * 1024


class ParseError(ValueError):
    """解析失败的原因（可展示给用户，不含文件内容）。"""


class NeedsOcr(ParseError):
    """要文字识别、但调用方要求先不识别（投料入口同步检查，识别放后台任务）。"""


SCANNED_MSG = "这是扫描件（几乎没有可提取的文字），平台未启用文字识别，请提供文字版 PDF 或 Word"


@dataclass
class Section:
    heading: str            # 标题路径，例如“值班管理规程 / 交接班”
    text: str


@dataclass
class ParsedDoc:
    kind: str               # docx / pdf / markdown / text
    sections: list[Section] = field(default_factory=list)
    pages: int = 0
    hidden: int = 0         # 入口清洗去掉的隐藏文字段数、不可见字符个数（B42）
    ocr: bool = False       # 四期 A50：正文来自文字识别
    ocr_confidence: float | None = None   # 文字识别平均置信度（0～100），非识别件为 None

    @property
    def chars(self) -> int:
        return sum(len(s.text) for s in self.sections)

    def full_text(self) -> str:
        return "\n\n".join(f"{s.heading}\n{s.text}" if s.heading else s.text for s in self.sections)

    def to_json(self) -> dict:
        return {"kind": self.kind, "pages": self.pages, "chars": self.chars, "ocr": self.ocr,
                "ocr_confidence": self.ocr_confidence, "sections": [asdict(s) for s in self.sections]}


def detect_kind(filename: str, data: bytes) -> str:
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    kind = EXTENSIONS.get(ext)
    if ext in (".xlsm", ".pptm", ".docm"):
        raise ParseError("带宏的 Office 文件不收，请另存为不含宏的格式")
    if kind is None:
        raise ParseError(f"只支持 {KINDS_MSG}；旧版 .doc 请另存为 .docx（.xls、.ppt 另存为 .xlsx、.pptx）")
    if kind in ZIP_PART and not data.startswith(b"PK\x03\x04"):
        raise ParseError(f"文件内容不是 .{kind} 格式")
    if kind == "pdf" and not data.lstrip()[:5].startswith(b"%PDF-"):
        raise ParseError("文件内容不是 PDF 格式")
    if kind == "image" and not data.startswith(IMAGE_MAGIC):
        raise ParseError("文件内容不是 PNG 或 JPEG 图片")
    if kind == "html" and not re.search(rb"<[a-zA-Z!]", data[:65536]):
        raise ParseError("文件内容不是网页格式")
    return kind


def parse(filename: str, data: bytes, allow_ocr: bool = True) -> ParsedDoc:
    if not data:
        raise ParseError("文件是空的")
    if len(data) > (limit := max_bytes()):
        raise ParseError(f"文件超过 {limit // 1024 // 1024}MB")
    kind = detect_kind(filename, data)
    if kind in ("pdf", "image") and allow_ocr and (seen := _recalled(data)) is not None:
        return seen
    if kind == "pdf":
        doc = _pdf(data, allow_ocr)
    elif kind == "image":
        doc = _image(data, allow_ocr)
    else:
        doc = {"docx": _docx, "markdown": _markdown, "html": _html, "text": _text,
               "xlsx": _xlsx, "pptx": _pptx, "oscal": _oscal}[kind](data)
    _clean(doc)
    doc.sections = [s for s in doc.sections if s.text.strip()]
    if not doc.sections:
        raise ParseError("没有解析出文字内容")
    if doc.chars > MAX_CHARS:
        raise ParseError(f"正文超过 {MAX_CHARS // 10000} 万字，请拆分后上传")
    if doc.ocr:
        _remember_ocr(data, doc)
    return doc


_OCR_SEEN: dict[str, ParsedDoc] = {}   # 原件 sha256 → 识别结果（同一进程内切条、核验多次解析同一原件时不再重识别）
_OCR_SEEN_MAX = 8


def _remember_ocr(data: bytes, doc: ParsedDoc) -> None:
    if len(_OCR_SEEN) >= _OCR_SEEN_MAX:
        _OCR_SEEN.pop(next(iter(_OCR_SEEN)))
    _OCR_SEEN[hashlib.sha256(data).hexdigest()] = doc


def _recalled(data: bytes) -> ParsedDoc | None:
    d = _OCR_SEEN.get(hashlib.sha256(data).hexdigest())
    return None if d is None else replace(d, sections=[replace(s) for s in d.sections])


def ocr_confidence(data: bytes) -> float | None:
    """本进程解析过、且来自文字识别的原件返回平均置信度；否则 None。"""
    d = _OCR_SEEN.get(hashlib.sha256(data).hexdigest())
    return None if d is None else d.ocr_confidence


def _ocr_doc(kind: str, pages: list) -> ParsedDoc:
    words = sum(p.words for p in pages)
    conf = round(sum(p.confidence * p.words for p in pages) / words, 1) if words else 0.0
    return ParsedDoc(kind, [Section(f"第 {i} 页", p.text.strip()) for i, p in enumerate(pages, 1) if p.text.strip()],
                     pages=len(pages), ocr=True, ocr_confidence=conf)


def _image(data: bytes, allow_ocr: bool) -> ParsedDoc:
    from . import ocr

    if not ocr.available():
        raise ParseError("图片要文字识别，平台未启用文字识别，请提供文字版 PDF 或 Word")
    if not allow_ocr:
        raise NeedsOcr("图片要文字识别")
    suffix = ".png" if data.startswith(IMAGE_MAGIC[0]) else ".jpg"
    try:
        return _ocr_doc("image", [ocr.image_bytes(data, suffix)])
    except ocr.OcrError as e:
        raise ParseError(str(e)) from e


_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)


def _clean(doc: ParsedDoc) -> None:
    """去掉不可见格式字符（Unicode Cf）和 Markdown 的 HTML 注释，计入 doc.hidden。"""
    from ..services.guard import invisible_count, strip_invisible

    for s in doc.sections:
        for part in ("heading", "text"):
            t = getattr(s, part)
            n = invisible_count(t)
            if doc.kind in ("markdown", "text"):
                t, k = _HTML_COMMENT.subn("", t)
                n += k
            if n:
                doc.hidden += n
                setattr(s, part, strip_invisible(t))


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _hidden_run(r) -> bool:
    rpr = r.find(_W + "rPr")
    v = rpr.find(_W + "vanish") if rpr is not None else None
    return v is not None and v.get(_W + "val") not in ("0", "false", "off")


def _visible(el, counter: list[int]) -> str:
    """段落或单元格里可见的文字：跳过隐藏文字的 run；修订删除的文字在 w:delText 里，本来就不取。"""
    out: list[str] = []
    for r in el.iter(_W + "r"):
        if _hidden_run(r):
            counter[0] += 1
            continue
        for t in r:
            if t.tag == _W + "t":
                out.append(t.text or "")
            elif t.tag == _W + "tab":
                out.append("\t")
            elif t.tag in (_W + "br", _W + "cr"):
                out.append("\n")
    return "".join(out)


# ---- 各格式 ----

def _decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ParseError("文本编码无法识别，请另存为 UTF-8")


def _text(data: bytes) -> ParsedDoc:
    text = _decode_text(data).replace("\r\n", "\n")
    return ParsedDoc("text", [Section("", p.strip()) for p in re.split(r"\n\s*\n", text) if p.strip()])


_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def _markdown(data: bytes) -> ParsedDoc:
    return ParsedDoc("markdown", _by_headings(
        ((len(m.group(1)), m.group(2)) if (m := _MD_HEADING.match(line)) else (0, line))
        for line in _decode_text(data).replace("\r\n", "\n").split("\n")))


_HTML_SKIP = {"script", "style", "noscript", "template", "head", "nav", "header", "footer", "aside",
              "form", "select", "button", "iframe", "svg", "object"}
_HTML_BLOCK = {"p", "div", "br", "li", "ul", "ol", "tr", "table", "section", "article", "main", "dd", "dt",
               "dl", "blockquote", "pre", "hr", "caption", "figure", "figcaption"}
_HTML_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_HTML_HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?![.\d])|"
                                r"opacity\s*:\s*0(?![.\d])", re.I)
_HTML_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_-]+)""", re.I)


class _HtmlText(HTMLParser):
    """收集 (标题级别, 文字) 行；跳过 _HTML_SKIP 里的元素整体，td/th 用“ | ”分隔。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[tuple[int, str]] = []
        self.skip = 0
        self.level = 0
        self.buf: list[str] = []
        self.hidden = 0             # B42 入口清洗：去掉的隐藏元素和注释个数
        self.hide_tag = ""
        self.hide_depth = 0

    @staticmethod
    def _is_hidden(attrs) -> bool:
        a = {k.lower(): (v or "") for k, v in attrs}
        return ("hidden" in a or a.get("aria-hidden", "").lower() == "true"
                or bool(_HTML_HIDDEN_STYLE.search(a.get("style", ""))))

    def handle_comment(self, data: str) -> None:
        self.hidden += 1

    def _end_line(self) -> None:
        # 只合并 ASCII 空白，保留法条里常见的全角空格
        text = re.sub(r"[ \t\r\n\f\v\xa0]+", " ", "".join(self.buf)).strip(" |")
        if text:
            self.lines.append((self.level, text))
        self.buf.clear()

    def handle_starttag(self, tag: str, attrs) -> None:
        if self.hide_tag:
            self.hide_depth += tag == self.hide_tag
            return
        if tag not in _HTML_VOID and self._is_hidden(attrs):    # 隐藏元素整体不取（B42 第②层）
            self.hide_tag, self.hide_depth = tag, 1
            self.hidden += 1
            return
        if tag in _HTML_SKIP:
            self.skip += 1
        elif self.skip:
            return
        elif re.fullmatch(r"h[1-6]", tag):
            self._end_line()
            self.level = int(tag[1])
        elif tag in _HTML_BLOCK:
            self._end_line()
        elif tag in ("td", "th") and self.buf:
            self.buf.append(" | ")

    def handle_startendtag(self, tag: str, attrs) -> None:
        if not self.skip and not self.hide_tag and tag in _HTML_BLOCK:
            self._end_line()

    def handle_endtag(self, tag: str) -> None:
        if self.hide_tag:
            if tag == self.hide_tag:
                self.hide_depth -= 1
                if not self.hide_depth:
                    self.hide_tag = ""
            return
        if tag in _HTML_SKIP:
            self.skip = max(0, self.skip - 1)
        elif self.skip:
            return
        elif re.fullmatch(r"h[1-6]", tag):
            self._end_line()
            self.level = 0
        elif tag in _HTML_BLOCK:
            self._end_line()

    def handle_data(self, data: str) -> None:
        if not self.skip and not self.hide_tag:
            self.buf.append(data)


def _html(data: bytes) -> ParsedDoc:
    text = None
    if m := _HTML_CHARSET.search(data[:4096]):
        try:
            text = data.decode(m.group(1).decode("ascii"))
        except (LookupError, UnicodeDecodeError):
            text = None
    p = _HtmlText()
    p.feed(text if text is not None else _decode_text(data))
    p.close()
    p._end_line()
    doc = ParsedDoc("html", _by_headings(p.lines))
    doc.hidden = p.hidden
    return doc


def _by_headings(lines) -> list[Section]:
    """lines：(标题级别, 文字)，级别 0 表示正文。按标题切成章节，标题路径用“ / ”连接。"""
    path: list[tuple[int, str]] = []
    sections: list[Section] = []
    buf: list[str] = []

    def flush():
        text = "\n".join(buf).strip()
        if text:
            sections.append(Section(" / ".join(t for _, t in path), text))
        buf.clear()

    for level, text in lines:
        if level:
            flush()
            while path and path[-1][0] >= level:
                path.pop()
            path.append((level, text.strip()[:100]))
        else:
            buf.append(text)
    flush()
    return sections


def _open_zip(kind: str, data: bytes) -> zipfile.ZipFile:
    """Office 文件头校验：必须是 zip、含对应主部件、不带宏、解压后不过大（压缩炸弹）。"""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ParseError(f"文件内容不是 .{kind} 格式") from e
    names = z.namelist()
    if ZIP_PART[kind] not in names:
        raise ParseError(f"文件内容不是 .{kind} 格式")
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        raise ParseError("带宏的 Office 文件不收，请另存为不含宏的格式")
    if sum(i.file_size for i in z.infolist()) > 20 * max_bytes():
        raise ParseError("文件解压后过大")
    return z


def _docx(data: bytes) -> ParsedDoc:
    import docx

    try:
        _open_zip("docx", data).close()
        d = docx.Document(io.BytesIO(data))
    except ParseError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ParseError("Word 文件无法打开（可能已损坏或加密）") from e

    hidden = [0]

    def lines():
        for block in _docx_blocks(d, hidden):
            if isinstance(block, str):
                yield 0, block
                continue
            text = _visible(block._p, hidden)
            style = (block.style.name or "") if block.style is not None else ""
            m = re.match(r"(?:Heading|标题)\s*(\d)", style)
            if m:
                yield int(m.group(1)), text
            elif style == "Title":
                yield 1, text
            else:
                yield 0, text

    doc = ParsedDoc("docx", _by_headings(lines()))
    doc.hidden = hidden[0]
    return doc


def _docx_blocks(d, hidden: list[int]):
    """按文档顺序给出段落和表格（表格转成“单元格 | 单元格”的行文字）。"""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in d.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            yield Paragraph(child, d)
        elif tag == "tbl":
            rows = []
            for row in Table(child, d).rows:
                cells = []
                for c in row.cells:
                    t = " ".join(_visible(p, hidden) for p in c._tc.iter(_W + "p")).strip().replace("\n", " ")
                    if not cells or cells[-1] != t:     # 合并单元格会重复出现
                        cells.append(t)
                rows.append(" | ".join(cells))
            yield "\n".join(rows)


def _pdf(data: bytes, allow_ocr: bool = True) -> ParsedDoc:
    import pypdf

    from . import ocr

    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:            # 只设所有者口令（限制打印复制）的用空口令打开；要打开口令的仍拒收
                opened = reader.decrypt("")
            except Exception:  # noqa: BLE001  如 AES 加密而未装解密库
                opened = 0
            if not opened:
                raise ParseError("PDF 已加密，请提供未加密的文件")
        n = len(reader.pages)
        if n > MAX_PDF_PAGES:
            raise ParseError(f"PDF 超过 {MAX_PDF_PAGES} 页，请拆分后上传")
        pages = [(p.extract_text() or "").strip() for p in reader.pages]
    except ParseError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ParseError("PDF 无法打开（可能已损坏）") from e
    total = sum(readable_chars(p) for p in pages)   # 字形码、点线、替身字文字层（#871、#949）按扫描件
    if n and total / n < SCANNED_CHARS_PER_PAGE:
        if not ocr.available(pdf=True):
            raise ParseError(SCANNED_MSG)
        if not allow_ocr:
            raise NeedsOcr("这是扫描件，要文字识别")
        try:
            return _ocr_doc("pdf", ocr.pdf_bytes(data, n))
        except ocr.OcrError as e:
            raise ParseError(str(e)) from e
    return ParsedDoc("pdf", [Section(f"第 {i} 页", p) for i, p in enumerate(pages, 1) if p], pages=n)


_X = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _xml(z: zipfile.ZipFile, name: str) -> ET.Element | None:
    """读 zip 里的 XML 部件；OOXML 不用 DTD，带 DOCTYPE 的一律拒收（防实体扩展、外部实体）。"""
    if name not in z.namelist():
        return None
    raw = z.read(name)
    head = raw.upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head or _has_dtd(raw):
        raise ParseError("文件含不安全的 XML 声明，已拒收")
    return ET.fromstring(raw)  # nosec B314  上一行已整段拒收 DOCTYPE/ENTITY，无实体扩展、外部实体可用


def _has_dtd(raw: bytes) -> bool:
    """按文件自身编码查 DOCTYPE（UTF-16 按字节查不到）；在进入 DTD 内部子集前就停（#1388，expat 的 DTD 类漏洞走不到）。"""
    class _Dtd(Exception):
        pass

    def stop(*_: object) -> None:
        raise _Dtd

    p = expat.ParserCreate()
    p.StartDoctypeDeclHandler = stop
    try:
        p.Parse(raw, True)
    except _Dtd:
        return True
    except expat.ExpatError:
        return False  # 不是合法 XML，交给 ET.fromstring 照原样报错
    return False


def _xlsx(data: bytes) -> ParsedDoc:
    """标准库读 .xlsx：工作表名取 workbook.xml，每个工作表一节、每行一段（单元格用“ | ”连），公式只取缓存值。"""
    sections: list[Section] = []
    hidden = 0
    try:
        with _open_zip("xlsx", data) as z:
            sst = _xml(z, "xl/sharedStrings.xml")
            shared = ["".join(t.text or "" for t in si.iter(_X + "t")) for si in sst] if sst is not None else []
            rels = _xml(z, "xl/_rels/workbook.xml.rels")
            target = {r.get("Id"): r.get("Target", "") for r in rels} if rels is not None else {}
            wb = _xml(z, "xl/workbook.xml")
            for i, sh in enumerate(wb.iter(_X + "sheet") if wb is not None else [], 1):
                if sh.get("state") in ("hidden", "veryHidden"):
                    hidden += 1                   # 隐藏工作表、隐藏行不取（B42 第②层）
                    continue
                t = target.get(sh.get(_R + "id"), f"worksheets/sheet{i}.xml").lstrip("/")
                ws = _xml(z, t if t.startswith("xl/") else "xl/" + t)
                if ws is None:
                    continue
                rows = []
                for row in ws.iter(_X + "row"):
                    if row.get("hidden") in ("1", "true"):
                        hidden += 1
                        continue
                    cells = [_xlsx_cell(c, shared) for c in row.iter(_X + "c")]
                    if any(cells):
                        rows.append(" | ".join(cells))
                sections.append(Section((sh.get("name") or f"工作表 {i}")[:100], "\n".join(rows)))
    except ParseError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ParseError("Excel 文件无法打开（可能已损坏或加密）") from e
    doc = ParsedDoc("xlsx", sections)
    doc.hidden = hidden
    return doc


def _xlsx_cell(c: ET.Element, shared: list[str]) -> str:
    if c.get("t") == "inlineStr":
        return "".join(t.text or "" for t in c.iter(_X + "t")).strip()
    v = c.find(_X + "v")                          # 公式 <f> 不取，只取缓存值 <v>
    if v is None or v.text is None:
        return ""
    if c.get("t") == "s":
        try:
            return shared[int(v.text)].strip()
        except (ValueError, IndexError):
            return ""
    return v.text.strip()


def _pptx(data: bytes) -> ParsedDoc:
    """python-pptx 读 .pptx：每页一节（标题作章节名，无标题用“第 n 页”），取文本框、表格、备注；隐藏页不取。"""
    from pptx import Presentation

    sections: list[Section] = []
    hidden = 0
    try:
        _open_zip("pptx", data).close()
        prs = Presentation(io.BytesIO(data))
        for n, slide in enumerate(prs.slides, 1):
            if slide._element.get("show") in ("0", "false"):
                hidden += 1
                continue
            title_shape = slide.shapes.title
            title = (title_shape.text_frame.text.strip() if title_shape is not None else "") or f"第 {n} 页"
            parts = [t for sh in slide.shapes if sh is not title_shape for t in _pptx_shape(sh)]
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame
                if notes is not None and notes.text.strip():
                    parts.append(notes.text.strip())
            sections.append(Section(title[:100], "\n".join(parts)))
    except ParseError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ParseError("PowerPoint 文件无法打开（可能已损坏或加密）") from e
    doc = ParsedDoc("pptx", sections)
    doc.hidden = hidden
    return doc


def _pptx_shape(sh) -> list[str]:
    if hasattr(sh, "shapes"):                     # 组合形状
        return [t for s in sh.shapes for t in _pptx_shape(s)]
    if getattr(sh, "has_table", False):
        return ["\n".join(" | ".join(c.text.strip().replace("\n", " ") for c in r.cells) for r in sh.table.rows)]
    if sh.has_text_frame and sh.text_frame.text.strip():
        return [sh.text_frame.text.strip()]
    return []


_OSCAL_ONLY = "JSON 只收 OSCAL 控制框架（catalog）"


def _oscal(data: bytes) -> ParsedDoc:
    """OSCAL catalog：每个 control（含增强项）一节，章节名“id title”，正文取 parts 的 prose；非 OSCAL catalog 拒收。"""
    try:
        root = json.loads(_decode_text(data))
    except (ValueError, ParseError) as e:
        raise ParseError(_OSCAL_ONLY) from e
    cat = root.get("catalog") if isinstance(root, dict) else None
    if not isinstance(cat, dict):
        raise ParseError(_OSCAL_ONLY)
    sections: list[Section] = []

    def prose(parts) -> list[str]:
        out: list[str] = []
        for p in parts if isinstance(parts, list) else []:
            if isinstance(p, dict):
                if isinstance(p.get("prose"), str) and p["prose"].strip():
                    out.append(p["prose"].strip())
                out += prose(p.get("parts"))
        return out

    def walk(node: dict) -> None:
        for key in ("controls", "groups"):
            for c in node.get(key) or []:
                if not isinstance(c, dict):
                    continue
                if key == "controls":
                    head = f"{c.get('id', '')} {c.get('title', '')}".strip()[:100]
                    sections.append(Section(head, "\n".join(prose(c.get("parts")))))
                walk(c)

    walk(cat)
    return ParsedDoc("oscal", sections)


# ---- 切分 ----

def chunk(sections: list[Section], size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[Section]:
    """按章节切片：短章节整段一片；长章节按段落累积到 size 左右，片与片之间重叠 overlap 字，保留标题路径。"""
    out: list[Section] = []
    for s in sections:
        text = s.text.strip()
        if len(text) <= size:
            out.append(Section(s.heading, text))
            continue
        paras = [p for p in re.split(r"\n+", text) if p.strip()]
        buf = ""
        for p in paras:
            while len(p) > size:                     # 单段超长：硬切
                head, p = p[:size], p[size - overlap:]
                if buf:
                    out.append(Section(s.heading, buf))
                    buf = ""
                out.append(Section(s.heading, head))
            if buf and len(buf) + len(p) + 1 > size:
                out.append(Section(s.heading, buf))
                buf = buf[-overlap:] + "\n" + p if overlap else p
            else:
                buf = f"{buf}\n{p}" if buf else p
        if buf.strip():
            out.append(Section(s.heading, buf))
    return out
