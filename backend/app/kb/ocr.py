"""四期 A50：扫描件 PDF 与图片的本地离线文字识别（Tesseract + poppler-utils 的 pdftoppm）。

- 只调本机命令（标准库 subprocess），不联网、不调模型、不加 Python 包；引擎装在 backend 镜像里（Dockerfile）。
- 每页限时 PAGE_TIMEOUT 秒，页数上限沿用 parse.MAX_PDF_PAGES；临时图片写在临时目录，用完即删。
- 置信度取 tesseract TSV 输出里词的平均置信度（0～100）；低于 KB_OCR_MIN_CONFIDENCE 的不进自动发布，转人工核对。
- 配置：KB_OCR_ENABLED（默认 true）、KB_OCR_LANGS（默认见 DEFAULT_LANGS）、KB_OCR_MIN_CONFIDENCE（默认 70），读 core.config.Settings。
- 五期 #701：每页先用主语种 KB_OCR_PRIMARY_LANGS（默认 chi_sim+eng，只取 KB_OCR_LANGS 里有的）识别，
  置信度低于 KB_OCR_MIN_CONFIDENCE 再用全语种重识别，取置信度高的一次（9 语种单页约 60s，主语种约 20s）。
  引擎缺失或关闭时 available() 为 False，解析退回原拒收提示。
- 识别出的正文只返回给调用方，不写日志。
- 六期 #1388 3c 隔离：上传资料是不可信输入。识别前再核一次真实类型（文件头）、图片像素上限、PDF 页数（解析层核过也再核），
  超限拒收、不调引擎；引擎子进程限内存（MEM_LIMIT_MB）、CPU 时间（PAGE_TIMEOUT）、写文件大小（FILE_LIMIT_MB）、单线程，
  环境变量只留最小集合（不带数据库地址和密钥），工作目录为本次临时目录；进程以镜像的非 root 用户 app 运行。
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess  # nosec B404  只调本机固定命令，参数不经 shell
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ..core.config import get_settings

DEFAULT_LANGS = "chi_sim+chi_tra+eng+fra+por+tha+vie+ind+msa"
PAGE_TIMEOUT = 120
DPI = 300
MEM_LIMIT_MB = 2048        # 引擎子进程虚拟内存上限（9 语种 tesseract 约 600 MB，留余量）
FILE_LIMIT_MB = 256        # 引擎子进程单个写出文件上限（300 dpi A3 PNG 约 30 MB）
MAX_PIXELS = 60_000_000    # 图片像素上限（300 dpi A1 约 7000×9900）
_PNG = bytes.fromhex("89504e470d0a1a0a")
_JPEG = bytes.fromhex("ffd8ff")
_ENV_KEEP = ("PATH", "LANG", "LC_ALL", "TESSDATA_PREFIX", "HOME")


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


def _child_env() -> dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    env["OMP_THREAD_LIMIT"] = "1"
    return env


def _limit_child() -> None:  # pragma: no cover  在子进程 fork 后执行
    import resource

    mb = 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (MEM_LIMIT_MB * mb, MEM_LIMIT_MB * mb))
    resource.setrlimit(resource.RLIMIT_CPU, (PAGE_TIMEOUT, PAGE_TIMEOUT))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT_MB * mb, FILE_LIMIT_MB * mb))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _run(args: list[str], timeout: int = PAGE_TIMEOUT, cwd: Path | None = None) -> subprocess.CompletedProcess[bytes]:
    posix = os.name == "posix"
    try:
        return subprocess.run(  # nosec B603 B607  固定命令名，PATH 由镜像决定，参数不经 shell
            args, capture_output=True, timeout=timeout, check=True, env=_child_env(), cwd=cwd,
            preexec_fn=_limit_child if posix else None, close_fds=True)  # noqa: PLW1509  只设 rlimit，不碰锁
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
    r = _run(["tesseract", str(path), "stdout", "-l", lang, "tsv"], cwd=path.parent)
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


def _image_size(data: bytes) -> tuple[int, int] | None:
    """PNG 读 IHDR，JPEG 扫 SOF 段；读不出返回 None（交引擎，受内存上限兜底）。"""
    if data.startswith(_PNG) and data[12:16] == b"IHDR":
        w, h = struct.unpack(">II", data[16:24])
        return w, h
    i = 2
    while i + 9 < len(data) and data[i] == 0xFF:
        marker, seg = data[i + 1], struct.unpack(">H", data[i + 2:i + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        i += 2 + seg
    return None


def check_image(data: bytes) -> str:
    """核真实类型与像素上限，返回后缀；不合格抛 OcrError。"""
    if data.startswith(_PNG):
        suffix = ".png"
    elif data.startswith(_JPEG):
        suffix = ".jpg"
    else:
        raise OcrError("文件类型不是 PNG 或 JPEG，拒收")
    size = _image_size(data)
    if size and size[0] * size[1] > MAX_PIXELS:
        raise OcrError("图片尺寸超限，请缩小后上传")
    return suffix


def image_bytes(data: bytes, suffix: str) -> OcrPage:
    suffix = check_image(data)
    with tempfile.TemporaryDirectory(prefix="kbocr-") as tmp:
        p = Path(tmp) / f"in{suffix}"
        p.write_bytes(data)
        return image(p)


def pdf_bytes(data: bytes, pages: int) -> list[OcrPage]:
    """逐页转图再识别；pages 为 PDF 页数（调用方已按 MAX_PDF_PAGES 拦过）。"""
    from .parse import MAX_PDF_PAGES

    if not data.lstrip()[:5].startswith(b"%PDF-"):
        raise OcrError("文件类型不是 PDF，拒收")
    if pages > MAX_PDF_PAGES:
        raise OcrError(f"页数超过 {MAX_PDF_PAGES} 页，请拆分后上传")
    out: list[OcrPage] = []
    with tempfile.TemporaryDirectory(prefix="kbocr-") as tmp:
        src = Path(tmp) / "in.pdf"
        src.write_bytes(data)
        for i in range(1, pages + 1):
            stem = Path(tmp) / f"p{i}"
            _run(cwd=Path(tmp), args=["pdftoppm", "-r", str(DPI), "-f", str(i), "-l", str(i), "-singlefile", "-png", str(src), str(stem)])
            png = stem.with_suffix(".png")
            out.append(image(png))
            png.unlink(missing_ok=True)
    return out
