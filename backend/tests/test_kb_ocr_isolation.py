"""六期 #1388 3c：文字识别隔离——上传资料是不可信输入。

识别前在 ocr.py 内再核一次真实类型与图片像素上限（解析层核过也再核，纵深防御），超限拒收、不调引擎；
引擎子进程限内存、CPU 时间、写文件大小，单线程，环境变量只留最小集合，工作目录为临时目录。
"""

import os
import struct
import zlib

import pytest

from app.kb import ocr

PNG_HEAD = bytes.fromhex("89504e470d0a1a0a")


def _png_header(w: int, h: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    return PNG_HEAD + struct.pack(">I", 13) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))


@pytest.fixture()
def no_engine(monkeypatch):
    calls: list[list[str]] = []

    def fake_run(args, timeout=ocr.PAGE_TIMEOUT, cwd=None):
        calls.append(args)
        raise AssertionError("不应调用识别引擎")

    monkeypatch.setattr(ocr, "_run", fake_run)
    return calls


def test_image_wrong_type_rejected_before_engine(no_engine):
    with pytest.raises(ocr.OcrError, match="类型"):
        ocr.image_bytes(b"%PDF-1.7 not an image", ".png")
    assert no_engine == []


def test_image_pixel_bomb_rejected_before_engine(no_engine):
    with pytest.raises(ocr.OcrError, match="尺寸"):
        ocr.image_bytes(_png_header(60000, 60000) + b"\0" * 32, ".png")
    assert no_engine == []


def test_pdf_wrong_type_rejected_before_engine(no_engine):
    with pytest.raises(ocr.OcrError, match="类型"):
        ocr.pdf_bytes(PNG_HEAD + b"\0" * 32, 1)
    assert no_engine == []


def test_pdf_too_many_pages_rejected(no_engine):
    from app.kb import parse

    with pytest.raises(ocr.OcrError, match="页数"):
        ocr.pdf_bytes(b"%PDF-1.7\n", parse.MAX_PDF_PAGES + 1)
    assert no_engine == []


def test_child_env_minimal():
    env = ocr._child_env()
    assert env["OMP_THREAD_LIMIT"] == "1"
    assert not {k for k in env if k not in {"PATH", "LANG", "LC_ALL", "OMP_THREAD_LIMIT", "TESSDATA_PREFIX", "HOME"}}
    assert not any("KEY" in k or "SECRET" in k or "PASSWORD" in k or "DATABASE" in k for k in env)


@pytest.mark.skipif(os.name != "posix", reason="资源限制只在 Linux 容器里生效")
def test_engine_child_has_resource_limits():
    r = ocr._run(["sh", "-c", "ulimit -v; ulimit -t; ulimit -f; pwd; env"])
    out = r.stdout.decode().splitlines()
    assert int(out[0]) * 1024 <= ocr.MEM_LIMIT_MB * 1024 * 1024
    assert int(out[1]) <= ocr.PAGE_TIMEOUT
    assert out[2] != "unlimited"
    assert "OMP_THREAD_LIMIT=1" in out
    assert not any(line.startswith("DATABASE_URL=") for line in out)


def _jpeg_header(w: int, h: int) -> bytes:
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0 = b"\xff\xc0" + struct.pack(">HBHH", 11, 8, h, w) + b"\x01\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof0 + b"\x00" * 16


def test_jpeg_pixel_bomb_rejected_before_engine(no_engine):
    with pytest.raises(ocr.OcrError, match="尺寸超限"):
        ocr.image_bytes(_jpeg_header(20000, 20000), ".jpg")
    assert no_engine == []


def test_jpeg_normal_size_passes_check():
    assert ocr._image_size(_jpeg_header(800, 600)) == (800, 600)
    assert ocr.check_image(_jpeg_header(800, 600)) == ".jpg"


def test_jpeg_without_sof_size_unknown():
    assert ocr._image_size(b"\xff\xd8" + b"\x00" * 20) is None
