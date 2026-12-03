"""四期 A50：扫描件 PDF 与图片的本地离线文字识别（Tesseract + poppler-utils 的 pdftoppm）。

- 只调本机命令（标准库 subprocess），不联网、不调模型、不加 Python 包；引擎装在 backend 镜像里（Dockerfile）。
- 每页限时 PAGE_TIMEOUT 秒，页数上限沿用 parse.MAX_PDF_PAGES；临时图片写在临时目录，用完即删。
- 置信度取 tesseract TSV 输出里词的平均置信度（0～100）；低于 KB_OCR_MIN_CONFIDENCE 的不进自动发布，转人工核对。
- 配置：KB_OCR_ENABLED（默认 true）、KB_OCR_LANGS（默认见 DEFAULT_LANGS）、KB_OCR_MIN_CONFIDENCE（默认 70），读 core.config.Settings。
- 五期 #701：每页先用主语种 KB_OCR_PRIMARY_LANGS（默认 chi_sim+eng，只取 KB_OCR_LANGS 里有的）识别，
  置信度低于 KB_OCR_MIN_CONFIDENCE 再用全语种重识别，取置信度高的一次（9 语种单页约 60s，主语种约 20s）。
  引擎缺失或关闭时 available() 为 False，解析退回原拒收提示。
- 识别出的正文只返回给调用方，不写日志。
"""

from __future__ import annotations

import shutil
import subprocess  # nosec B404  只调本机固定命令，参数不经 shell
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ..core.config import get_settings

DEFAULT_LANGS = "chi_sim+chi_tra+eng+fra+por+tha+vie+ind+msa"
PAGE_TIMEOUT = 120
DPI = 300


class OcrError(RuntimeError):
    """识别失败（不含文件内容）。"""


@dataclass
class OcrPage:
    text: str
    confidence: float       # 本页词平均置信度，0～100；没识别出词为 0
    words: int


def enabled() -> bool:
    return get_settings().kb_ocr_enabled


def langs() -> str:
    return get_settings().kb_ocr_langs.strip() or DEFAULT_LANGS


def primary_langs() -> str:
    """主语种：KB_OCR_PRIMARY_LANGS 与全语种的交集，保持原顺序；为空或等于全语种时只跑一遍。"""
    full = langs().split("+")
    want = set(get_settings().kb_ocr_primary_langs.strip().split("+")) - {""}
    return "+".join(x for x in full if x in want)


def min_confidence() -> float:
    return get_settings().kb_ocr_min_confidence


def available(pdf: bool = False) -> bool:
    if not enabled() or shutil.which("tesseract") is None:
        return False
    return not pdf or shutil.which("pdftoppm") is not None


def _run(args: list[str], timeout: int = PAGE_TIMEOUT) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(args, capture_output=True, timeout=timeout, check=True)  # nosec B603 B607  固定命令名，PATH 由镜像决定
    except subprocess.TimeoutExpired as e:
        raise OcrError("文字识别超时") from e
    except (subprocess.CalledProcessError, OSError) as e:
        raise OcrError("文字识别失败") from e


def parse_tsv(tsv: str) -> OcrPage:
    """tesseract TSV：level 5 为词；按块、段、行重组文字，置信度取词平均。"""
    lines: dict[tuple[str, str, str], list[str]] = {}
    confs: list[float] = []
    rows = tsv.splitlines()
    for row in rows[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5":
            continue
        word = cols[11].strip()
        try:
            conf = float(cols[10])
        except ValueError:
            continue
        if not word or conf < 0:
            continue
        confs.append(conf)
        lines.setdefault((cols[2], cols[3], cols[4]), []).append(word)
    text = "\n".join(_join(ws) for ws in lines.values())
    return OcrPage(text=text, confidence=round(sum(confs) / len(confs), 1) if confs else 0.0, words=len(confs))


def _join(words: list[str]) -> str:
    """中文词之间不加空格，其他语言加空格。"""
    out = ""
    for w in words:
        if out and not (_cjk(out[-1]) and _cjk(w[0])):
            out += " "
        out += w
    return out


def _cjk(ch: str) -> bool:
    return "㐀" <= ch <= "鿿" or "豈" <= ch <= "﫿"


def _tesseract(path: Path, lang: str) -> OcrPage:
    r = _run(["tesseract", str(path), "stdout", "-l", lang, "tsv"])
    return parse_tsv(r.stdout.decode("utf-8", "replace"))


def image(path: Path) -> OcrPage:
    full, primary = langs(), primary_langs()
    if not primary or primary == full:
        return _tesseract(path, full)
    first = _tesseract(path, primary)
    if first.confidence >= min_confidence():
        return first
    second = _tesseract(path, full)
    return second if second.confidence > first.confidence else first


def image_bytes(data: bytes, suffix: str) -> OcrPage:
    with tempfile.TemporaryDirectory(prefix="kbocr-") as tmp:
        p = Path(tmp) / f"in{suffix}"
        p.write_bytes(data)
        return image(p)


def pdf_bytes(data: bytes, pages: int) -> list[OcrPage]:
    """逐页转图再识别；pages 为 PDF 页数（调用方已按 MAX_PDF_PAGES 拦过）。"""
    out: list[OcrPage] = []
    with tempfile.TemporaryDirectory(prefix="kbocr-") as tmp:
        src = Path(tmp) / "in.pdf"
        src.write_bytes(data)
        for i in range(1, pages + 1):
            stem = Path(tmp) / f"p{i}"
            _run(["pdftoppm", "-r", str(DPI), "-f", str(i), "-l", str(i), "-singlefile", "-png", str(src), str(stem)])
            png = stem.with_suffix(".png")
            out.append(image(png))
            png.unlink(missing_ok=True)
    return out
